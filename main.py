"""Command-Line Banking & Transaction Log Engine (Interactive CLI).

Provides a menu-driven terminal interface built on top of `BankingEngine`,
allowing users to create accounts, perform deposits/withdrawals/transfers,
inspect nested dictionary account records, and audit the persistent ledger.
"""

from __future__ import annotations

import argparse
from decimal import Decimal
import json
from typing import Any

from banking_engine import (
    VALID_ACCOUNT_TYPES,
    BankingEngine,
    BankingError,
)


def _prompt(text: str, *, default: str | None = None) -> str:
    """Prompt the user for input with an optional default value."""
    suffix = f" [{default}]" if default is not None else ""
    raw = input(f"{text}{suffix}: ").strip()
    if not raw and default is not None:
        return default
    return raw


def _print_header(title: str) -> None:
    """Print a clean section banner."""
    bar = "=" * 62
    print(f"\n{bar}\n  {title}\n{bar}")


def _print_receipt(tx: dict[str, Any]) -> None:
    """Display a formatted transaction receipt."""
    print("\n--- Transaction Receipt ---")
    print(f"  TX ID          : {tx['tx_id']}")
    print(f"  Timestamp      : {tx['timestamp']}")
    print(f"  Account ID     : {tx['account_id']}")
    print(f"  Type           : {tx['type']}")
    print(f"  Status         : {tx['status']}")
    print(f"  Amount         : ${Decimal(tx['amount']):,.2f}")
    print(f"  Balance Before : ${Decimal(tx['balance_before']):,.2f}")
    print(f"  Balance After  : ${Decimal(tx['balance_after']):,.2f}")
    if "counterparty_id" in tx:
        print(f"  Counterparty   : {tx['counterparty_id']}")
    if tx.get("note"):
        print(f"  Note           : {tx['note']}")
    print("---------------------------")


def _print_ledger_table(entries: list[dict[str, Any]]) -> None:
    """Display ledger entries in a readable tabular format."""
    if not entries:
        print("\nNo ledger entries found.")
        return

    print(
        f"\n{'TX ID':<15} {'Timestamp':<25} {'Acct':<9} "
        f"{'Type':<14} {'Amount':>10} {'After':>10}  {'Status'}"
    )
    print("-" * 102)
    for tx in entries:
        amt = f"${Decimal(tx['amount']):,.2f}"
        after = f"${Decimal(tx['balance_after']):,.2f}"
        print(
            f"{tx['tx_id']:<15} {tx['timestamp']:<25} {tx['account_id']:<9} "
            f"{tx['type']:<14} {amt:>10} {after:>10}  {tx['status']}"
        )


def handle_create_account(engine: BankingEngine) -> None:
    """Interactive handler to open a new account."""
    _print_header("Create New Bank Account")
    holder = _prompt("Account Holder Name")
    print(f"Available Types: {', '.join(VALID_ACCOUNT_TYPES)}")
    acc_type = _prompt("Account Type", default="Savings")
    initial = _prompt("Initial Deposit ($)", default="0.00")
    custom_id = _prompt("Custom Account ID (leave blank to auto-generate)", default="")

    acc_id, tx = engine.create_account(
        holder_name=holder,
        account_type=acc_type,
        initial_deposit=initial,
        account_id=custom_id or None,
    )
    print(f"\nAccount '{acc_id}' created successfully.")
    _print_receipt(tx)


def handle_deposit(engine: BankingEngine) -> None:
    """Interactive handler to deposit funds into an account."""
    _print_header("Deposit Funds")
    acc_id = _prompt("Account ID")
    amount = _prompt("Deposit Amount ($)")
    note = _prompt("Transaction Note", default="Cash deposit")

    tx = engine.deposit(acc_id, amount, note=note)
    print("\nDeposit recorded.")
    _print_receipt(tx)


def handle_withdraw(engine: BankingEngine) -> None:
    """Interactive handler to withdraw funds from an account."""
    _print_header("Withdraw Funds")
    acc_id = _prompt("Account ID")
    amount = _prompt("Withdrawal Amount ($)")
    note = _prompt("Transaction Note", default="Cash withdrawal")

    tx = engine.withdraw(acc_id, amount, note=note)
    print("\nWithdrawal recorded.")
    _print_receipt(tx)


def handle_transfer(engine: BankingEngine) -> None:
    """Interactive handler to transfer funds between two accounts."""
    _print_header("Transfer Funds")
    src_id = _prompt("From Account ID")
    dst_id = _prompt("To Account ID")
    amount = _prompt("Transfer Amount ($)")
    note = _prompt("Transfer Note", default="Account transfer")

    debit_tx, credit_tx = engine.transfer(src_id, dst_id, amount, note=note)
    print("\nTransfer completed.")
    _print_receipt(debit_tx)
    _print_receipt(credit_tx)


def handle_account_summary(engine: BankingEngine) -> None:
    """Interactive handler to inspect balance and nested dictionary record."""
    _print_header("Account Balance & Summary")
    acc_id = _prompt("Account ID")
    account = engine.get_account(acc_id)
    profile = account["profile"]
    fin = account["financials"]

    print(f"\nAccount ID       : {acc_id.strip().upper()}")
    print(f"Holder Name      : {profile['holder_name']}")
    print(f"Account Type     : {profile['account_type']}")
    print(f"Status           : {profile['status']}")
    print(f"Created At       : {profile['created_at']}")
    print(f"Current Balance  : ${fin['balance']:,.2f}")
    print(f"Total Deposited  : ${fin['total_deposited']:,.2f}")
    print(f"Total Withdrawn  : ${fin['total_withdrawn']:,.2f}")
    print(f"Tx Count         : {fin['transaction_count']}")

    show_raw = _prompt("Show raw nested dictionary structure? (y/n)", default="n")
    if show_raw.lower() == "y":
        serializable = {
            "profile": profile,
            "financials": {
                "balance": str(fin["balance"]),
                "total_deposited": str(fin["total_deposited"]),
                "total_withdrawn": str(fin["total_withdrawn"]),
                "transaction_count": fin["transaction_count"],
            },
            "recent_transactions": account["recent_transactions"],
        }
        print("\nNested Dictionary Payload:")
        print(json.dumps({acc_id.strip().upper(): serializable}, indent=2))

    if account["recent_transactions"]:
        print("\nRecent Transactions (Cached in Account):")
        _print_ledger_table(account["recent_transactions"])


def handle_list_accounts(engine: BankingEngine) -> None:
    """Display all accounts stored in the nested dictionary registry."""
    _print_header("All Accounts")
    accounts = engine.list_accounts()
    if not accounts:
        print("\nNo accounts registered yet.")
        return

    print(
        f"\n{'ID':<10} {'Holder Name':<22} {'Type':<10} "
        f"{'Status':<8} {'Balance':>12} {'Txns':>6}"
    )
    print("-" * 74)
    for acc_id, data in accounts.items():
        profile = data["profile"]
        fin = data["financials"]
        bal = f"${fin['balance']:,.2f}"
        print(
            f"{acc_id:<10} {profile['holder_name'][:21]:<22} {profile['account_type']:<10} "
            f"{profile['status']:<8} {bal:>12} {fin['transaction_count']:>6}"
        )


def handle_view_ledger(engine: BankingEngine) -> None:
    """View transaction records from the persistent ledger file."""
    _print_header("Persistent Transaction Ledger")
    acc_filter = _prompt("Filter by Account ID (leave blank for all)", default="")
    limit_raw = _prompt("Max recent entries to show (leave blank for all)", default="")
    limit = int(limit_raw) if limit_raw.isdigit() else None

    entries = engine.read_ledger(account_id=acc_filter or None, limit=limit)
    print(f"\nLedger File: {engine.ledger_path.resolve()}")
    _print_ledger_table(entries)


def handle_toggle_status(engine: BankingEngine) -> None:
    """Freeze or reactivate an account."""
    _print_header("Freeze / Reactivate Account")
    acc_id = _prompt("Account ID")
    status = _prompt("New Status (ACTIVE / FROZEN)")
    tx = engine.set_account_status(acc_id, status)
    print("\nAccount status updated.")
    _print_receipt(tx)


def handle_verify_integrity(engine: BankingEngine) -> None:
    """Verify that nested dictionary balances reconcile with the ledger file."""
    _print_header("Ledger Integrity Audit")
    report = engine.verify_ledger_integrity()
    print(f"\nAccounts Checked     : {report['accounts_checked']}")
    print(f"Total Ledger Entries : {report['total_ledger_entries']}")
    print(f"Integrity Status     : {'PASSED' if report['is_valid'] else 'FAILED'}")
    if report["discrepancies"]:
        print("\nDiscrepancies Detected:")
        for issue in report["discrepancies"]:
            print(f"  - {issue}")


MENU_OPTIONS = {
    "1": ("Create Account", handle_create_account),
    "2": ("Deposit Funds", handle_deposit),
    "3": ("Withdraw Funds", handle_withdraw),
    "4": ("Transfer Funds", handle_transfer),
    "5": ("Account Balance & Summary", handle_account_summary),
    "6": ("List All Accounts", handle_list_accounts),
    "7": ("View Persistent Ledger", handle_view_ledger),
    "8": ("Freeze / Reactivate Account", handle_toggle_status),
    "9": ("Verify Ledger Integrity", handle_verify_integrity),
}


def run_cli(data_dir: str = "data") -> None:
    """Run the interactive Command-Line Banking & Transaction Log Engine."""
    engine = BankingEngine(data_dir=data_dir)
    _print_header("Command-Line Banking & Transaction Log Engine")
    print(f"  Data Directory : {engine.data_dir.resolve()}")
    print(f"  Ledger File    : {engine.ledger_path.name}")
    print(f"  Loaded Accts   : {len(engine.accounts)}")

    while True:
        print("\nMain Menu:")
        for key, (label, _) in MENU_OPTIONS.items():
            print(f"  [{key}] {label}")
        print("  [0] Exit")

        try:
            choice = input("\nSelect an option: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nExiting Banking Engine. Goodbye!")
            break

        if choice == "0":
            print("Exiting Banking Engine. Goodbye!")
            break

        action = MENU_OPTIONS.get(choice)
        if action is None:
            print("Invalid selection. Please choose a number from 0 to 9.")
            continue

        _, handler = action
        try:
            handler(engine)
        except BankingError as exc:
            print(f"\n[Error] {exc}")
        except (EOFError, KeyboardInterrupt):
            print("\nOperation cancelled.")


def main() -> None:
    """CLI entrypoint."""
    parser = argparse.ArgumentParser(
        description="Command-Line Banking & Transaction Log Engine"
    )
    parser.add_argument(
        "--data-dir",
        default="data",
        help="Directory where accounts.json and transaction_ledger.jsonl are stored.",
    )
    args = parser.parse_args()
    run_cli(data_dir=args.data_dir)


if __name__ == "__main__":
    main()
