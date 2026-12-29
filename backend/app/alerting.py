"""Alerting system for change notifications.

Integrates with change_log writes, evaluates alert rules, sends email/Slack,
and records delivery outcomes.
"""

import asyncio
import json
import logging
import smtplib
from email.message import EmailMessage
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from . import models
from .config import settings
from .database import AsyncSessionLocal

logger = logging.getLogger(__name__)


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
                logger.error(f"Email send failed after {max_attempts} attempts: {e}", exc_info=True)
                return False
            else:
                logger.warning(f"Email send attempt {attempt} failed, retrying: {e}")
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
                logger.error(f"Slack send failed after {max_attempts} attempts: {e}", exc_info=True)
                return False
            else:
                logger.warning(f"Slack send attempt {attempt} failed, retrying: {e}")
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
        f"Old value: {change_log.old_value}",
        f"New value: {change_log.new_value}",
        f"Changed at: {change_log.changed_at}",
        f"Source: {change_log.change_source}",
    ]
    body = "\n".join(body_lines)
    
    # Check channel configuration
    if channel == "email":
        if not (settings.smtp_host and settings.smtp_user and settings.smtp_password and settings.alert_email_to):
            logger.warning("Email channel not configured, skipping delivery")
            return
    elif channel == "slack":
        if not settings.slack_webhook_url:
            logger.warning("Slack channel not configured, skipping delivery")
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
        error_summary = str(e)
        # Ensure no secret values leak
        if settings.smtp_password in error_summary:
            error_summary = error_summary.replace(settings.smtp_password, "***")
        if settings.slack_webhook_url in error_summary:
            error_summary = error_summary.replace(settings.slack_webhook_url, "***")
    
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
            logger.error(f"Alert dispatch failed for change_log {change_log_id}: {e}", exc_info=True)
            await session.rollback()


def schedule_alert_dispatch(change_log_id: int) -> None:
    """Schedule alert dispatch as a background task.
    
    Call this from crud._log after adding the change_log row.
    """
    try:
        asyncio.create_task(dispatch_alerts(change_log_id))
    except Exception as e:
        logger.error(f"Failed to schedule alert dispatch: {e}", exc_info=True)