from stock_platform.infrastructure.trading.miniqmt_interface import MiniQMTInterface


def test_miniqmt_does_not_claim_connection_without_real_adapter():
    interface = MiniQMTInterface({"enabled": True, "account_id": "demo-account"})

    success, message = interface.connect()

    assert not success
    assert not interface.is_connected()
    assert "未接入真实 MiniQMT" in message
