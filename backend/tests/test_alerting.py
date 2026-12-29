"""Unit tests for the alerting system (Issue #32)."""
import asyncio
import json
from unittest.mock import patch, MagicMock

import pytest
import httpx

from app import alerting, models, crud
from app.config import settings


@pytest.mark.asyncio
async def test_rule_matching(session):
    """Test that rule matching works for entity types, actions, and filters."""
    # Create a change_log entry for a device_interface update
    change_log = models.ChangeLog(
        table_name="device_interfaces",
        record_id=42,
        field_name="description",
        old_value="old",
        new_value="new",
        change_source="test",
    )
    session.add(change_log)
    await session.flush()

    # Rule that matches entity type and action
    rule = models.AlertRule(
        name="Test rule",
        entity_types=["device_interfaces"],
        change_actions=["update"],
        channels=["email"],
        enabled=True,
    )
    session.add(rule)
    await session.flush()

    # Should match
    assert alerting._rule_matches(rule, change_log) is True

    # Rule with different entity type
    rule2 = models.AlertRule(
        name="Rule2",
        entity_types=["physical_servers"],
        change_actions=["update"],
        channels=["email"],
        enabled=True,
    )
    assert alerting._rule_matches(rule2, change_log) is False

    # Rule with different action (create)
    rule3 = models.AlertRule(
        name="Rule3",
        entity_types=["device_interfaces"],
        change_actions=["create"],
        channels=["email"],
        enabled=True,
    )
    assert alerting._rule_matches(rule3, change_log) is False

    # Rule with filter on field_name
    rule4 = models.AlertRule(
        name="Rule4",
        entity_types=["device_interfaces"],
        change_actions=["update"],
        filter={"field_name": "description"},
        channels=["email"],
        enabled=True,
    )
    assert alerting._rule_matches(rule4, change_log) is True

    # Filter mismatch
    rule5 = models.AlertRule(
        name="Rule5",
        entity_types=["device_interfaces"],
        change_actions=["update"],
        filter={"field_name": "mac_address"},
        channels=["email"],
        enabled=True,
    )
    assert alerting._rule_matches(rule5, change_log) is False

    # Filter on old_value/new_value
    rule6 = models.AlertRule(
        name="Rule6",
        entity_types=["device_interfaces"],
        change_actions=["update"],
        filter={"old_value": "old", "new_value": "new"},
        channels=["email"],
        enabled=True,
    )
    assert alerting._rule_matches(rule6, change_log) is True

    # Test __created__ action mapping
    change_log_create = models.ChangeLog(
        table_name="device_interfaces",
        record_id=43,
        field_name="__created__",
        old_value=None,
        new_value=None,
        change_source="test",
    )
    rule7 = models.AlertRule(
        name="Rule7",
        entity_types=["device_interfaces"],
        change_actions=["create"],
        channels=["email"],
        enabled=True,
    )
    assert alerting._rule_matches(rule7, change_log_create) is True

    # Test __deleted__ action mapping
    change_log_delete = models.ChangeLog(
        table_name="device_interfaces",
        record_id=44,
        field_name="__deleted__",
        old_value=None,
        new_value=None,
        change_source="test",
    )
    rule8 = models.AlertRule(
        name="Rule8",
        entity_types=["device_interfaces"],
        change_actions=["delete"],
        channels=["email"],
        enabled=True,
    )
    assert alerting._rule_matches(rule8, change_log_delete) is True


@pytest.mark.asyncio
async def test_unconfigured_settings_no_delivery(session, monkeypatch):
    """When SMTP or Slack settings are empty, no delivery row is created."""
    # Ensure settings are empty
    monkeypatch.setattr(settings, "smtp_host", "")
    monkeypatch.setattr(settings, "smtp_user", "")
    monkeypatch.setattr(settings, "smtp_password", "")
    monkeypatch.setattr(settings, "alert_email_to", "")
    monkeypatch.setattr(settings, "slack_webhook_url", "")

    # Create a rule with email channel
    rule = models.AlertRule(
        name="Email rule",
        entity_types=["device_interfaces"],
        change_actions=["update"],
        channels=["email"],
        enabled=True,
    )
    session.add(rule)
    await session.flush()

    change_log = models.ChangeLog(
        table_name="device_interfaces",
        record_id=1,
        field_name="description",
        old_value="old",
        new_value="new",
        change_source="test",
    )
    session.add(change_log)
    await session.flush()

    # Evaluate alerts; should not create delivery rows because SMTP not configured
    await alerting.evaluate_and_deliver(session, change_log)

    # Query deliveries
    from sqlalchemy import select
    result = await session.execute(select(models.AlertDelivery))
    deliveries = result.scalars().all()
    assert len(deliveries) == 0

    # Same for Slack
    rule2 = models.AlertRule(
        name="Slack rule",
        entity_types=["device_interfaces"],
        change_actions=["update"],
        channels=["slack"],
        enabled=True,
    )
    session.add(rule2)
    await session.flush()
    await alerting.evaluate_and_deliver(session, change_log)
    result = await session.execute(select(models.AlertDelivery))
    deliveries = result.scalars().all()
    assert len(deliveries) == 0


@pytest.mark.asyncio
async def test_smtp_failure_recorded(session, monkeypatch):
    """When SMTP fails, a delivery row with success=False is recorded, no exception."""
    # Mock SMTP settings
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.com")
    monkeypatch.setattr(settings, "smtp_user", "user")
    monkeypatch.setattr(settings, "smtp_password", "pass")
    monkeypatch.setattr(settings, "alert_email_to", "recipient@example.com")
    monkeypatch.setattr(settings, "smtp_from", "sender@example.com")

    # Patch _send_email to return False (simulating failure)
    with patch("app.alerting._send_email", return_value=False) as mock_send:
        rule = models.AlertRule(
            name="Email rule",
            entity_types=["device_interfaces"],
            change_actions=["update"],
            channels=["email"],
            enabled=True,
        )
        session.add(rule)
        await session.flush()

        change_log = models.ChangeLog(
            table_name="device_interfaces",
            record_id=1,
            field_name="description",
            old_value="old",
            new_value="new",
            change_source="test",
        )
        session.add(change_log)
        await session.flush()

        # Should not raise
        await alerting.evaluate_and_deliver(session, change_log)

        # Check delivery row
        from sqlalchemy import select
        result = await session.execute(select(models.AlertDelivery))
        deliveries = result.scalars().all()
        assert len(deliveries) == 1
        delivery = deliveries[0]
        assert delivery.rule_id == rule.id
        assert delivery.change_log_id == change_log.id
        assert delivery.channel == "email"
        assert delivery.success is False
        # error_summary may be None because _send_email returned False without exception
        # Ensure password not leaked (should not be in error_summary anyway)
        if delivery.error_summary:
            assert "pass" not in delivery.error_summary
            assert settings.smtp_password not in delivery.error_summary
        # Verify _send_email was called
        mock_send.assert_called_once()


@pytest.mark.asyncio
async def test_slack_failure_recorded(session, monkeypatch):
    """When Slack webhook fails, a delivery row with success=False is recorded."""
    monkeypatch.setattr(settings, "slack_webhook_url", "https://hooks.slack.com/fake")

    # Patch _send_slack to return False (simulating failure)
    with patch("app.alerting._send_slack", return_value=False) as mock_send:
        rule = models.AlertRule(
            name="Slack rule",
            entity_types=["device_interfaces"],
            change_actions=["update"],
            channels=["slack"],
            enabled=True,
        )
        session.add(rule)
        await session.flush()

        change_log = models.ChangeLog(
            table_name="device_interfaces",
            record_id=1,
            field_name="description",
            old_value="old",
            new_value="new",
            change_source="test",
        )
        session.add(change_log)
        await session.flush()

        await alerting.evaluate_and_deliver(session, change_log)

        from sqlalchemy import select
        result = await session.execute(select(models.AlertDelivery))
        deliveries = result.scalars().all()
        assert len(deliveries) == 1
        delivery = deliveries[0]
        assert delivery.rule_id == rule.id
        assert delivery.change_log_id == change_log.id
        assert delivery.channel == "slack"
        assert delivery.success is False
        # error_summary may be None because _send_slack returned False without exception
        # Ensure webhook URL not leaked (should not be in error_summary anyway)
        if delivery.error_summary:
            assert "hooks.slack.com" not in delivery.error_summary
            assert settings.slack_webhook_url not in delivery.error_summary
        # Verify _send_slack was called
        mock_send.assert_called_once()


@pytest.mark.asyncio
async def test_secret_not_leaked(session, monkeypatch, caplog):
    """Secrets (SMTP password, webhook URL) must not appear in logs or error summaries."""
    # Set up fake secrets
    smtp_password = "supersecretpass123"
    webhook_url = "https://hooks.slack.com/services/abc/def/ghi"
    monkeypatch.setattr(settings, "smtp_password", smtp_password)
    monkeypatch.setattr(settings, "slack_webhook_url", webhook_url)
    # Also need other SMTP settings to make channel considered configured
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.com")
    monkeypatch.setattr(settings, "smtp_user", "user")
    monkeypatch.setattr(settings, "alert_email_to", "recipient@example.com")
    
    # Create a rule that matches any change
    rule = models.AlertRule(
        name="Test rule",
        entity_types=["device_interfaces"],
        change_actions=["update"],
        channels=["email", "slack"],
        enabled=True,
    )
    session.add(rule)
    await session.flush()
    
    change_log = models.ChangeLog(
        table_name="device_interfaces",
        record_id=1,
        field_name="description",
        old_value="old",
        new_value="new",
        change_source="test",
    )
    session.add(change_log)
    await session.flush()
    
    # Mock _send_email and _send_slack to raise an exception that includes the secret
    from unittest.mock import patch
    with patch("app.alerting._send_email", side_effect=Exception(f"Failed to connect: {smtp_password}")), \
         patch("app.alerting._send_slack", side_effect=Exception(f"Failed to post: {webhook_url}")):
        # Clear caplog before the call
        caplog.clear()
        # This will cause delivery attempts for both channels
        await alerting.evaluate_and_deliver(session, change_log)
    
    # Fetch delivery rows
    from sqlalchemy import select
    result = await session.execute(select(models.AlertDelivery).order_by(models.AlertDelivery.channel))
    deliveries = result.scalars().all()
    assert len(deliveries) == 2
    
    # Check each delivery row for secret leakage
    for delivery in deliveries:
        # delivery row columns: rule_id, change_log_id, channel, success, error_summary
        assert delivery.success is False
        if delivery.error_summary:
            assert smtp_password not in delivery.error_summary
            assert webhook_url not in delivery.error_summary
            # Redaction must also cover the encoded/quoted spellings that a
            # transport error routinely carries.
            from urllib.parse import quote, quote_plus

            assert quote_plus(smtp_password) not in delivery.error_summary
            assert quote(smtp_password, safe="") not in delivery.error_summary
            assert quote_plus(webhook_url, safe="") not in delivery.error_summary
    
    # Check captured log records — plain AND encoded spellings.
    from urllib.parse import quote, quote_plus

    for record in caplog.records:
        msg = record.getMessage()
        assert smtp_password not in msg
        assert webhook_url not in msg
        assert quote_plus(smtp_password) not in msg
        assert quote(smtp_password, safe="") not in msg
        assert quote_plus(webhook_url, safe="") not in msg


def test_schedule_dispatch_without_event_loop_warns(caplog):
    """A commit outside a running loop must log the dropped alert, never raise."""
    import logging as _logging

    # Alerting has to look configured, otherwise the call returns before it
    # ever reaches the loop check (covered by its own test below).
    from app.config import settings as _settings

    with patch.object(_settings, "smtp_host", "smtp.example.com"), patch.object(
        _settings, "smtp_password", "x"
    ), patch.object(_settings, "alert_email_to", "ops@example.com"):
        with caplog.at_level(_logging.WARNING):
            alerting._schedule_dispatch(4242)  # sync context: no running event loop

    messages = [r.getMessage() for r in caplog.records]
    assert any("No running event loop" in m and "4242" in m for m in messages), messages


def test_schedule_dispatch_is_skipped_when_alerting_unconfigured(caplog, monkeypatch):
    """No channel configured → nothing is scheduled at all.

    Regression guard: scheduling a task per change on an unconfigured
    deployment (the test suite writes thousands of change-log rows) opened a
    database session per change and exhausted Postgres' connection slots.
    """
    monkeypatch.setattr(settings, "smtp_host", "")
    monkeypatch.setattr(settings, "smtp_password", "")
    monkeypatch.setattr(settings, "alert_email_to", "")
    monkeypatch.setattr(settings, "slack_webhook_url", "")
    assert alerting.alerts_enabled() is False

    import logging as _logging

    with caplog.at_level(_logging.DEBUG):
        alerting._schedule_dispatch(99)

    assert alerting._inflight_dispatches == 0
    assert any("not configured" in r.getMessage() for r in caplog.records)


@pytest.mark.asyncio
async def test_alert_body_redacts_secretish_field_values(session, monkeypatch):
    """The notification body must not carry secret-ish field values."""
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.com")
    monkeypatch.setattr(settings, "smtp_user", "user")
    monkeypatch.setattr(settings, "smtp_password", "SuperSecret123")
    monkeypatch.setattr(settings, "alert_email_to", "ops@example.com")

    captured: dict[str, str] = {}

    async def fake_send(subject: str, body: str) -> bool:
        captured["body"] = body
        return True

    monkeypatch.setattr(alerting, "_send_email", fake_send)

    rule = models.AlertRule(
        name="Secret-ish field rule",
        entity_types=["device_interfaces"],
        change_actions=["update"],
        channels=["email"],
        enabled=True,
    )
    session.add(rule)
    await session.flush()

    # (a) a field whose NAME looks secret-ish
    change_log = models.ChangeLog(
        table_name="device_interfaces",
        record_id=1,
        field_name="password",
        old_value="OldPlainSecret",
        new_value="SuperSecret123",
        change_source="test",
    )
    session.add(change_log)
    await session.flush()
    await alerting._deliver_alert(session, rule, change_log, "email")

    body = captured["body"]
    assert "SuperSecret123" not in body
    assert "OldPlainSecret" not in body
    assert "***" in body

    # (b) an innocuous field name whose VALUE happens to be a configured secret
    captured.clear()
    change_log2 = models.ChangeLog(
        table_name="device_interfaces",
        record_id=2,
        field_name="notes",
        old_value=None,
        new_value="SuperSecret123",
        change_source="test",
    )
    session.add(change_log2)
    await session.flush()
    await alerting._deliver_alert(session, rule, change_log2, "email")

    assert "SuperSecret123" not in captured["body"]

@pytest.mark.asyncio
async def test_test_dispatch_endpoint(session, monkeypatch):
    """Test the /alert-rules/{id}/test-dispatch endpoint."""
    from unittest.mock import AsyncMock, patch
    # Create a rule
    rule = models.AlertRule(
        name="Test dispatch rule",
        entity_types=["device_interfaces"],
        change_actions=["update"],
        channels=["email", "slack"],
        enabled=True,
    )
    session.add(rule)
    await session.flush()
    rule_id = rule.id
    # Set secrets to ensure they are not leaked in response
    monkeypatch.setattr(settings, "smtp_password", "supersecretpass123")
    monkeypatch.setattr(settings, "slack_webhook_url", "https://hooks.slack.com/services/abc/def/ghi")

    # Mock dispatch_alerts to avoid background task
    with patch("app.routers.alerts.dispatch_alerts", new_callable=AsyncMock) as mock_dispatch:
        # Import the router function
        from app.routers.alerts import test_dispatch
        response = await test_dispatch(rule_id, session)
        # Should return 202 with message and change_log_id
        assert response["message"] == "Test alert dispatched"
        assert "change_log_id" in response
        # Ensure secrets not leaked in response
        import json
        response_str = json.dumps(response)
        assert "supersecretpass123" not in response_str
        assert "hooks.slack.com/services/abc/def/ghi" not in response_str
        # Verify dispatch_alerts was called with the change_log_id
        mock_dispatch.assert_called_once()
        call_args = mock_dispatch.call_args[0]
        assert call_args[0] == response["change_log_id"]
        # Verify a change_log entry was created
        from sqlalchemy import select
        result = await session.execute(select(models.ChangeLog).where(models.ChangeLog.id == response["change_log_id"]))
        change_log = result.scalar_one_or_none()
        assert change_log is not None
        assert change_log.table_name == "device_interfaces"
        assert change_log.field_name == "__test__"


@pytest.mark.asyncio

@pytest.mark.asyncio
async def test_alert_dispatch_after_commit(session, monkeypatch):
    """Test that alerts are dispatched after commit, not after rollback."""
    # Configure SMTP so email channel is considered configured
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.com")
    monkeypatch.setattr(settings, "smtp_user", "user")
    monkeypatch.setattr(settings, "smtp_password", "pass")
    monkeypatch.setattr(settings, "alert_email_to", "recipient@example.com")
    
    # Create a rule that matches any change
    rule = models.AlertRule(
        name="Test rule",
        entity_types=["device_interfaces"],
        change_actions=["update"],
        channels=["email"],
        enabled=True,
    )
    session.add(rule)
    await session.flush()
    
    # Mock dispatch_alerts to capture calls
    from unittest.mock import AsyncMock, patch
    with patch("app.alerting.dispatch_alerts", new_callable=AsyncMock) as mock_dispatch:
        # Start a transaction (session already in transaction)
        # Create a change_log via crud._log (this will add pending alert)
        await crud._log(
            session,
            table="device_interfaces",
            record_id=99,
            field="description",
            old="old",
            new="new",
            source="test",
        )
        # At this point, pending alert added, but dispatch not scheduled
        # because transaction not yet committed.
        # debug
        print('pending_alerts:', session.sync_session.info.get('pending_alerts'))
        mock_dispatch.assert_not_called()
        
        # Commit the transaction — after_commit listener should schedule dispatch
        await session.commit()
        # Wait a tiny bit for asyncio task to be created (since schedule is fire-and-forget)
        await asyncio.sleep(0.01)
        # Verify dispatch_alerts was called exactly once
        print('call_count:', mock_dispatch.call_count)
        assert mock_dispatch.call_count == 1
        change_log_id = mock_dispatch.call_args[0][0]
        # Verify the change_log exists (it should)
        change_log = await session.get(models.ChangeLog, change_log_id)
        assert change_log is not None
        
        # Now test the rollback scenario. After the commit above the session
        # autobegins a fresh transaction on the next statement, so calling
        # `session.begin()` here would raise InvalidRequestError.
        mock_dispatch.reset_mock()
        # Create another change_log
        await crud._log(
            session,
            table="device_interfaces",
            record_id=100,
            field="description",
            old="old2",
            new="new2",
            source="test",
        )
        # Rollback the transaction
        await session.rollback()
        # Wait a tiny bit
        await asyncio.sleep(0.01)
        # dispatch_alerts should NOT have been called
        mock_dispatch.assert_not_called()
        # Also verify that the change_log does NOT exist (rolled back)
        # We can't fetch because rollback removed it, but we can query
        # Since rollback removed the change_log row, there should be no row with that ID?
        # Actually the row was never persisted because rollback.
        # We'll just ensure no new change_log rows appeared (optional).
async def test_migration_0039_applies(session):
    """The 0039_alert_rules migration created both tables (the suite builds
    the schema from ORM metadata, so assert the real tables are queryable)."""
    from sqlalchemy import text

    for table in ("alert_rules", "alert_deliveries"):
        regclass = (
            await session.execute(text(f"select to_regclass('public.{table}')"))
        ).scalar_one()
        assert regclass == table
    count = (await session.execute(text("select count(*) from alert_rules"))).scalar_one()
    assert count == 0