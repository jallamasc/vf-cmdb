"""Alerting system for change notifications.

Integrates with change_log writes, evaluates alert rules, sends email/Slack,
and records delivery outcomes.
"""

import asyncio
import json
import re
import logging
import smtplib
from email.message import EmailMessage
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
import sqlalchemy.event
import urllib.parse

from . import models
from .config import settings
from .database import AsyncSessionLocal

logger = logging.getLogger(__name__)


def _redact_secrets(text: str) -> str:
    """Replace any configured secret values with ***."""
    if not text:
        return text
    # SMTP password
    if settings.smtp_password:
        text = text.replace(settings.smtp_password, "***")
        # URL-encoded version
        encoded = urllib.parse.quote(settings.smtp_password, safe='')
        if encoded != settings.smtp_password:
            text = text.replace(encoded, "***")
    # Slack webhook URL
    if settings.slack_webhook_url:
        text = text.replace(settings.slack_webhook_url, "***")
        encoded = urllib.parse.quote(settings.slack_webhook_url, safe='')
        if encoded != settings.slack_webhook_url:
            text = text.replace(encoded, "***")
    return text


def _redact_field_value(field_name: str, value: Any) -> str:
    """If field_name looks secret-ish, redact the value entirely."""
    if field_name is None:
        return str(value) if value is not None else ''
    pattern = r'(password|passwd|secret|token|key|credential|webhook|auth)'
    if re.search(pattern, field_name, re.IGNORECASE):
        return '***'
    return str(value) if value is not None else ''


def alerts_enabled() -> bool:
    """True when at least one delivery channel is configured.

    Nothing else can ever be delivered, so an unconfigured deployment must not
    even *schedule* work: on a busy host (and in the test suite, which writes
    thousands of change-log rows) a task per change would open a database
    session per change and exhaust Postgres' connection slots.
    """
    email_ready = bool(settings.smtp_host and settings.smtp_password and settings.alert_email_to)
    return email_ready or bool(settings.slack_webhook_url)


# Bounded in-flight dispatch: a ceiling on concurrent `dispatch_alerts` tasks,
# each of which holds its own session. Past the cap a change is dropped with a
# loud warning instead of piling up connections.
_MAX_INFLIGHT_DISPATCHES = 8
_inflight_dispatches = 0


async def _dispatch_with_slot(change_log_id: int) -> None:
    """Run one dispatch while holding one of the bounded in-flight slots."""
    global _inflight_dispatches
    try:
        await dispatch_alerts(change_log_id)
    finally:
        _inflight_dispatches -= 1


def _schedule_dispatch(change_log_id: int) -> None:
    """Schedule one alert dispatch on the running event loop. Never raises.

    Called from the synchronous `after_commit` SQLAlchemy event. In a context
    with no running loop (a script, a management command, a provisioning hook)
    `asyncio.create_task` raises RuntimeError: that must not take the writer
    down, but the dropped alert has to be visible in the log — never silent.
    """
    global _inflight_dispatches

    if not alerts_enabled():
        logger.debug(
            "Alerting is not configured; skipping dispatch for change_log %s", change_log_id
        )
        return

    if _inflight_dispatches >= _MAX_INFLIGHT_DISPATCHES:
        logger.warning(
            "Alert dispatch queue is full (%s in flight); dropping alert for change_log %s",
            _inflight_dispatches,
            change_log_id,
        )
        return

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        # No loop here (script, management command, provisioning hook): the
        # alert is dropped, but loudly — never silently.
        logger.warning(
            "No running event loop; alert for change_log %s was not dispatched", change_log_id
        )
        return
    try:
        _inflight_dispatches += 1
        asyncio.create_task(_dispatch_with_slot(change_log_id))
    except Exception as e:  # pragma: no cover - defensive
        _inflight_dispatches -= 1
        logger.error(
            "Failed to schedule alert dispatch: %s", _redact_secrets(str(e)), exc_info=True
        )


def _attach_alert_listeners(session):
    """Attach after_commit and after_rollback listeners to a session if not already attached."""
    sync_session = session.sync_session
    if sync_session.info.get('_alert_listeners_attached'):
        return
    # Ensure sync_session.info has pending_alerts list
    sync_session.info.setdefault('pending_alerts', [])
    
    @sqlalchemy.event.listens_for(sync_session, 'after_commit')
    def after_commit(session):
        pending = session.info.get('pending_alerts', [])
        logger.info(f"After commit, scheduling {len(pending)} alerts")
        session.info['pending_alerts'] = []  # clear for next transaction
        for change_log_id in pending:
            logger.info(f"Dispatching alert for change_log {change_log_id}")
            _schedule_dispatch(change_log_id)
    
    @sqlalchemy.event.listens_for(sync_session, 'after_rollback')
    def after_rollback(session):
        # discard pending alerts on rollback
        session.info['pending_alerts'] = []
    
    logger.info(f"Alert listeners attached to session")
    sync_session.info['_alert_listeners_attached'] = True


def _add_pending_alert(session, change_log_id):
    """Record a change_log ID to be processed after commit."""
    _attach_alert_listeners(session)
    session.sync_session.info.setdefault('pending_alerts', []).append(change_log_id)

def _action_from_field_name(field_name: str | None) -> str:
    """Map change_log.field_name to a change action."""
    if field_name == "__created__":
        return "create"
    if field_name == "__deleted__":
        return "delete"
    # any other field name indicates an update (field change)
    return "update"


def _rule_matches(rule: models.AlertRule, change_log: models.ChangeLog) -> bool:
    """Return True if the rule matches this change_log entry."""
    # entity type (table) matches
    if change_log.table_name not in rule.entity_types:
        return False
    
    # change action matches
    action = _action_from_field_name(change_log.field_name)
    if action not in rule.change_actions:
        return False
    
    # optional filter
    if rule.filter:
        # simple equality matching for field_name, old_value, new_value
        if "field_name" in rule.filter and rule.filter["field_name"] != change_log.field_name:
            return False
        if "old_value" in rule.filter and rule.filter["old_value"] != change_log.old_value:
            return False
        if "new_value" in rule.filter and rule.filter["new_value"] != change_log.new_value:
            return False
        # TODO: support regex/contains?
    
    return True


async def _send_email(subject: str, body: str) -> bool:
    """Send an email using SMTP settings.
    
    Returns True on success, False on failure.
    """
    if not settings.smtp_host or not settings.smtp_user or not settings.smtp_password:
        logger.warning("SMTP not configured, skipping email")
        return False
    
    # recipient from ALERT_EMAIL_TO setting
    to = settings.alert_email_to
    if not to:
        logger.warning("No email recipient configured (ALERT_EMAIL_TO)")
        return False
    
    from_email = settings.smtp_from or settings.smtp_user
    if not from_email:
        logger.warning("No sender email configured")
        return False
    
    max_attempts = 3
    timeout = 30  # seconds
    
    for attempt in range(1, max_attempts + 1):
        try:
            msg = EmailMessage()
            msg["Subject"] = subject
            msg["From"] = from_email
            msg["To"] = to
            msg.set_content(body)
            
            # Use asyncio.to_thread to avoid blocking the event loop
            def sync_send():
                if settings.smtp_port == 465:
                    with smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=timeout) as server:
                        server.login(settings.smtp_user, settings.smtp_password)
                        server.send_message(msg)
                else:
                    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=timeout) as server:
                        server.starttls()
                        server.login(settings.smtp_user, settings.smtp_password)
                        server.send_message(msg)
            
            await asyncio.to_thread(sync_send)
            logger.info(f"Email sent to {to}")
            return True
        except Exception as e:
            if attempt == max_attempts:
                logger.error(f"Email send failed after {max_attempts} attempts: {_redact_secrets(str(e))}", exc_info=True)
                return False
            else:
                logger.warning(f"Email send attempt {attempt} failed, retrying: {_redact_secrets(str(e))}")
                await asyncio.sleep(1)  # brief delay before retry
    return False  # should not reach here


async def _send_slack(message: str) -> bool:
    """Send a Slack message via incoming webhook.
    
    Returns True on success, False on failure.
    """
    if not settings.slack_webhook_url:
        logger.warning("Slack webhook URL not configured, skipping Slack")
        return False
    
    max_attempts = 3
    timeout = 10.0  # seconds per attempt
    
    for attempt in range(1, max_attempts + 1):
        try:
            async with httpx.AsyncClient() as client:
                resp = await client.post(
                    settings.slack_webhook_url,
                    json={"text": message},
                    timeout=timeout,
                )
                resp.raise_for_status()
            logger.info("Slack message sent")
            return True
        except Exception as e:
            if attempt == max_attempts:
                logger.error(f"Slack send failed after {max_attempts} attempts: {_redact_secrets(str(e))}", exc_info=True)
                return False
            else:
                logger.warning(f"Slack send attempt {attempt} failed, retrying: {_redact_secrets(str(e))}")
                await asyncio.sleep(1)  # brief delay before retry
    return False  # should not reach here


async def _deliver_alert(
    session: AsyncSession,
    rule: models.AlertRule,
    change_log: models.ChangeLog,
    channel: str,
) -> models.AlertDelivery:
    """Attempt delivery via a single channel, record the outcome."""
    # Generate notification content
    action = _action_from_field_name(change_log.field_name)
    subject = f"[{settings.app_name}] {action} on {change_log.table_name} {change_log.record_id}"
    body_lines = [
        f"Table: {change_log.table_name}",
        f"Record ID: {change_log.record_id}",
        f"Field: {change_log.field_name}",
        f"Old value: {_redact_field_value(change_log.field_name, change_log.old_value)}",
        f"New value: {_redact_field_value(change_log.field_name, change_log.new_value)}",
        f"Changed at: {change_log.changed_at}",
        f"Source: {change_log.change_source}",
    ]
    body = "\n".join(body_lines)
    body = _redact_secrets(body)

    # Skip delivery if channel not configured (no warning — _send_email/_send_slack will log)
    if channel == "email":
        if not (settings.smtp_host and settings.smtp_user and settings.smtp_password and settings.alert_email_to):
            logger.debug("Skipping email delivery because SMTP configuration missing")
            return
    elif channel == "slack":
        if not settings.slack_webhook_url:
            logger.debug("Skipping Slack delivery because webhook URL missing")
            return

    success = False
    error_summary = None
    
    try:
        if channel == "email":
            success = await _send_email(subject, body)
        elif channel == "slack":
            # Slack message format: plain text with newlines
            success = await _send_slack(body)
        else:
            error_summary = f"Unknown channel {channel}"
    except Exception as e:
        error_summary = _redact_secrets(str(e))
    
    delivery = models.AlertDelivery(
        rule_id=rule.id,
        change_log_id=change_log.id,
        channel=channel,
        success=success,
        error_summary=error_summary,
    )
    session.add(delivery)
    await session.flush()  # assign ID
    return delivery


async def evaluate_and_deliver(
    session: AsyncSession,
    change_log: models.ChangeLog,
) -> None:
    """Find matching rules and deliver alerts.
    
    This function is called synchronously within the same transaction as the
    change_log write. It will evaluate rules, attempt deliveries, and record
    delivery rows. Delivery attempts are performed asynchronously but still
    within this transaction; network failures are caught and logged, and do not
    propagate exceptions.
    """
    # Fetch all enabled alert rules
    result = await session.execute(
        select(models.AlertRule).where(models.AlertRule.enabled == True)
    )
    rules = result.scalars().all()
    
    for rule in rules:
        if not _rule_matches(rule, change_log):
            continue
        
        # Deliver via each enabled channel
        for channel in rule.channels:
            await _deliver_alert(session, rule, change_log, channel)


async def dispatch_alerts(change_log_id: int) -> None:
    """Background task: fetch change_log by ID and evaluate alerts.
    
    This is intended to be called as a fire‑and‑forget task after the
    change_log row is committed, to avoid blocking the original transaction.
    """
    async with AsyncSessionLocal() as session:
        try:
            change_log = await session.get(models.ChangeLog, change_log_id)
            if change_log is None:
                logger.warning(f"ChangeLog {change_log_id} not found")
                return
            await evaluate_and_deliver(session, change_log)
            await session.commit()
        except Exception as e:
            logger.error(f"Alert dispatch failed for change_log {change_log_id}: {_redact_secrets(str(e))}", exc_info=True)
            await session.rollback()


