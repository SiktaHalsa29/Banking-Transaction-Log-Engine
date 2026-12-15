# Command-Line Banking & Transaction Log Engine (Python PBL)

A Project-Based Learning (PBL) implementation of a **Command-Line Banking & Transaction Log Engine** built using Python's standard library. It manages customer accounts, deposits, withdrawals, transfers, and account balances in **nested dictionaries** while continuously appending every transaction event to an **append-only persistent ledger file**.

---

## Learning Objectives & Key Concepts

- **Nested Dictionaries for State Modeling**: Organizes each account into structured sub-dictionaries (`profile`, `financials`, and `recent_transactions`).
- **Continuous Append-Only Ledger (`JSON Lines`)**: Every event (`ACCOUNT_OPEN`, `DEPOSIT`, `WITHDRAWAL`, `TRANSFER_OUT`, `TRANSFER_IN`, `STATUS_CHANGE`, and even `FAILED_INSUFFICIENT_FUNDS` attempts) is immediately flushed and synced (`os.fsync`) to `data/transaction_ledger.jsonl`.
- **Exact Monetary Precision**: Uses Python's `decimal.Decimal` (quantized to 2 decimal places) instead of binary floats to eliminate rounding drift.
- **State Recovery & Ledger Reconciliation**: Persists an atomic snapshot (`data/accounts.json`), can reconstruct the full nested dictionary state solely from `transaction_ledger.jsonl` if the snapshot is absent, and provides an integrity audit comparing live balances against a full ledger replay.

---

## Nested Dictionary Data Model

```python
accounts = {
    "ACC1001": {
        "profile": {
            "holder_name": "Alice Johnson",
            "account_type": "Savings",
            "created_at": "2026-12-14T15:45:00+05:30",
            "status": "ACTIVE",
        },
        "financials": {
            "balance": Decimal("1500.00"),
            "total_deposited": Decimal("2000.00"),
            "total_withdrawn": Decimal("500.00"),
            "transaction_count": 3,
        },
        "recent_transactions": [
            # Last 10 ledger records for quick mini-statements
        ],
    }
}
```

---

## Project Structure

- [banking_engine.py](file:///c:/Users/Rajdeep/Documents/Banking/banking_engine.py) — Core `BankingEngine` class, nested dictionary state management, `Decimal` validation, append-only ledger writer, recovery, and integrity verifier.
- [main.py](file:///c:/Users/Rajdeep/Documents/Banking/main.py) — Interactive menu-driven CLI application.
- [tests/test_banking_engine.py](file:///c:/Users/Rajdeep/Documents/Banking/tests/test_banking_engine.py) — Automated `unittest` suite covering operations, validation, recovery, and audit checks.
- `data/` — Runtime directory (created automatically) storing `accounts.json` and `transaction_ledger.jsonl`.

---

## How to Run

### 1. Start the Interactive CLI

```powershell
python main.py
```

Optional custom data directory:

```powershell
python main.py --data-dir my_bank_data
```

### 2. CLI Menu Options

1. **Create Account** — Opens a `Savings`, `Checking`, or `Business` account with an optional initial deposit.
2. **Deposit Funds** — Credits an active account and appends a `DEPOSIT` log entry.
3. **Withdraw Funds** — Debits an active account (blocks overdrafts and logs failed attempts).
4. **Transfer Funds** — Moves funds between two distinct active accounts (`TRANSFER_OUT` + `TRANSFER_IN`).
5. **Account Balance & Summary** — Displays balances, statistics, recent transactions, and an option to inspect the raw nested dictionary.
6. **List All Accounts** — Prints a summary table of all accounts in the registry.
7. **View Persistent Ledger** — Reads `data/transaction_ledger.jsonl` (with optional account ID filter and row limit).
8. **Freeze / Reactivate Account** — Toggles account status between `ACTIVE` and `FROZEN`.
9. **Verify Ledger Integrity** — Replays the persistent ledger from line 1 and verifies every account balance matches.

### 3. Run the Unit Tests

```powershell
python -m unittest discover -s tests -v
```
