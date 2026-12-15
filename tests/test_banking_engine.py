"""Unit tests for the Command-Line Banking & Transaction Log Engine."""

from decimal import Decimal
import json
from pathlib import Path
import tempfile
import unittest

from banking_engine import (
    AccountAlreadyExistsError,
    AccountInactiveError,
    AccountNotFoundError,
    BankingEngine,
    BankingError,
    InsufficientFundsError,
    InvalidAmountError,
)


class TestBankingEngine(unittest.TestCase):
    """Covers nested dictionary state, ledger persistence, and error handling."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.temp_dir.name)
        self.engine = BankingEngine(data_dir=self.data_dir)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_create_account_and_nested_dictionary_schema(self) -> None:
        acc_id, open_tx = self.engine.create_account(
            holder_name="Alice Johnson",
            account_type="Savings",
            initial_deposit="250.00",
        )
        self.assertEqual(acc_id, "ACC1001")
        self.assertEqual(open_tx["type"], "ACCOUNT_OPEN")
        self.assertEqual(open_tx["balance_after"], "250.00")

        record = self.engine.accounts[acc_id]
        self.assertEqual(record["profile"]["holder_name"], "Alice Johnson")
        self.assertEqual(record["profile"]["account_type"], "Savings")
        self.assertEqual(record["profile"]["status"], "ACTIVE")
        self.assertEqual(record["financials"]["balance"], Decimal("250.00"))
        self.assertEqual(record["financials"]["total_deposited"], Decimal("250.00"))
        self.assertEqual(record["financials"]["total_withdrawn"], Decimal("0.00"))
        self.assertEqual(record["financials"]["transaction_count"], 1)
        self.assertEqual(len(record["recent_transactions"]), 1)

    def test_deposit_and_withdraw_update_balances_and_ledger(self) -> None:
        acc_id, _ = self.engine.create_account("Bob Smith", "Checking", "100.00")
        dep_tx = self.engine.deposit(acc_id, "45.50", note="Paycheck")
        wdr_tx = self.engine.withdraw(acc_id, "30.25", note="Groceries")

        self.assertEqual(dep_tx["balance_after"], "145.50")
        self.assertEqual(wdr_tx["balance_after"], "115.25")

        acc = self.engine.get_account(acc_id)
        self.assertEqual(acc["financials"]["balance"], Decimal("115.25"))
        self.assertEqual(acc["financials"]["total_deposited"], Decimal("145.50"))
        self.assertEqual(acc["financials"]["total_withdrawn"], Decimal("30.25"))
        self.assertEqual(acc["financials"]["transaction_count"], 3)

        ledger = self.engine.read_ledger(account_id=acc_id)
        self.assertEqual(
            [entry["type"] for entry in ledger],
            ["ACCOUNT_OPEN", "DEPOSIT", "WITHDRAWAL"],
        )

    def test_insufficient_funds_is_rejected_and_logged(self) -> None:
        acc_id, _ = self.engine.create_account("Carol Lee", "Savings", "50.00")

        with self.assertRaises(InsufficientFundsError):
            self.engine.withdraw(acc_id, "75.00", note="ATM attempt")

        acc = self.engine.get_account(acc_id)
        self.assertEqual(acc["financials"]["balance"], Decimal("50.00"))

        ledger = self.engine.read_ledger(account_id=acc_id)
        self.assertEqual(len(ledger), 2)
        self.assertEqual(ledger[-1]["status"], "FAILED_INSUFFICIENT_FUNDS")
        self.assertEqual(ledger[-1]["balance_after"], "50.00")

    def test_transfer_between_accounts(self) -> None:
        src, _ = self.engine.create_account("Sender", "Checking", "500.00")
        dst, _ = self.engine.create_account("Receiver", "Savings", "100.00")

        debit_tx, credit_tx = self.engine.transfer(src, dst, "125.75", note="Rent share")
        self.assertEqual(debit_tx["type"], "TRANSFER_OUT")
        self.assertEqual(debit_tx["counterparty_id"], dst)
        self.assertEqual(credit_tx["type"], "TRANSFER_IN")
        self.assertEqual(credit_tx["counterparty_id"], src)

        self.assertEqual(
            self.engine.get_account(src)["financials"]["balance"],
            Decimal("374.25"),
        )
        self.assertEqual(
            self.engine.get_account(dst)["financials"]["balance"],
            Decimal("225.75"),
        )

    def test_invalid_inputs_and_account_errors(self) -> None:
        self.engine.create_account("Dave", account_id="CUSTOM1")
        with self.assertRaises(AccountAlreadyExistsError):
            self.engine.create_account("Dave 2", account_id="CUSTOM1")

        with self.assertRaises(AccountNotFoundError):
            self.engine.deposit("NOPE999", "10.00")

        for bad_amount in ("0", "-5.00", "abc", "12.345"):
            with self.assertRaises(InvalidAmountError):
                self.engine.deposit("CUSTOM1", bad_amount)

        with self.assertRaises(BankingError):
            self.engine.transfer("CUSTOM1", "CUSTOM1", "10.00")

    def test_frozen_account_blocks_monetary_operations(self) -> None:
        acc_id, _ = self.engine.create_account("Eve", "Savings", "200.00")
        self.engine.set_account_status(acc_id, "FROZEN")

        with self.assertRaises(AccountInactiveError):
            self.engine.deposit(acc_id, "10.00")
        with self.assertRaises(AccountInactiveError):
            self.engine.withdraw(acc_id, "10.00")

        self.engine.set_account_status(acc_id, "ACTIVE")
        self.engine.deposit(acc_id, "10.00")
        self.assertEqual(
            self.engine.get_account(acc_id)["financials"]["balance"],
            Decimal("210.00"),
        )

    def test_persistence_across_restarts_and_ledger_recovery(self) -> None:
        acc1, _ = self.engine.create_account("Frank", "Savings", "300.00")
        acc2, _ = self.engine.create_account("Grace", "Business", "1000.00")
        self.engine.deposit(acc1, "50.00")
        self.engine.transfer(acc2, acc1, "200.00")

        # Reload normally from accounts.json
        reloaded = BankingEngine(data_dir=self.data_dir)
        self.assertEqual(
            reloaded.get_account(acc1)["financials"]["balance"],
            Decimal("550.00"),
        )
        self.assertEqual(
            reloaded.get_account(acc2)["financials"]["balance"],
            Decimal("800.00"),
        )

        # Delete accounts.json and ensure full recovery from persistent ledger file
        (self.data_dir / "accounts.json").unlink()
        recovered = BankingEngine(data_dir=self.data_dir)
        self.assertEqual(
            recovered.get_account(acc1)["financials"]["balance"],
            Decimal("550.00"),
        )
        self.assertEqual(
            recovered.get_account(acc2)["financials"]["balance"],
            Decimal("800.00"),
        )
        self.assertEqual(
            recovered.get_account(acc1)["profile"]["holder_name"],
            "Frank",
        )

    def test_ledger_integrity_verification_and_tamper_detection(self) -> None:
        acc_id, _ = self.engine.create_account("Henry", "Checking", "400.00")
        self.engine.deposit(acc_id, "100.00")

        ok_report = self.engine.verify_ledger_integrity()
        self.assertTrue(ok_report["is_valid"])
        self.assertEqual(ok_report["accounts_checked"], 1)
        self.assertEqual(ok_report["total_ledger_entries"], 2)

        # Simulate out-of-sync balance in memory
        self.engine.accounts[acc_id]["financials"]["balance"] = Decimal("999.00")
        bad_report = self.engine.verify_ledger_integrity()
        self.assertFalse(bad_report["is_valid"])
        self.assertEqual(len(bad_report["discrepancies"]), 1)

    def test_ledger_file_is_valid_jsonl(self) -> None:
        acc_id, _ = self.engine.create_account("Ivy", "Savings", "75.00")
        self.engine.deposit(acc_id, "25.00")

        lines = (self.data_dir / "transaction_ledger.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 2)
        parsed = [json.loads(line) for line in lines]
        self.assertEqual(parsed[0]["type"], "ACCOUNT_OPEN")
        self.assertEqual(parsed[1]["type"], "DEPOSIT")


if __name__ == "__main__":
    unittest.main()
