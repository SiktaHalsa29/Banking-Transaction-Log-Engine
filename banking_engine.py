"""Core banking and persistent transaction log engine.

Manages customer accounts, deposits, withdrawals, transfers, and balances
using a nested dictionary data model while continuously appending every
transaction event to an append-only JSON Lines ledger file.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal, InvalidOperation
import json
import os
from pathlib import Path
from typing import Any
from uuid import uuid4

QUANTIZE_CENT = Decimal("0.01")
RECENT_TX_LIMIT = 10
VALID_ACCOUNT_TYPES = ("Savings", "Checking", "Business")


class BankingError(Exception):
    """Base exception for all banking engine errors."""


class AccountAlreadyExistsError(BankingError):
    """Raised when attempting to create an account with an existing ID."""


class AccountNotFoundError(BankingError):
    """Raised when an account ID does not exist in the registry."""


class InvalidAmountError(BankingError):
    """Raised when a monetary amount is non-numeric, non-positive, or malformed."""


class InsufficientFundsError(BankingError):
    """Raised when a withdrawal or transfer exceeds the available balance."""


class AccountInactiveError(BankingError):
    """Raised when operating on a non-active account."""


def _now_iso() -> str:
    """Return the current local timestamp in ISO-8601 format (seconds precision)."""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def parse_amount(value: Decimal | int | float | str, *, allow_zero: bool = False) -> Decimal:
    """Parse and validate a monetary value into a 2-decimal-place Decimal.

    Args:
        value: Input monetary value.
        allow_zero: Whether 0.00 is permitted (e.g., for initial account opening).

    Returns:
        Validated Decimal quantized to two decimal places.

    Raises:
        InvalidAmountError: If the value is invalid, non-finite, negative,
            zero (when not allowed), or has more than 2 decimal places.
    """
    if isinstance(value, bool):
        raise InvalidAmountError("Amount cannot be a boolean value.")

    try:
        dec = value if isinstance(value, Decimal) else Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise InvalidAmountError(f"Invalid monetary amount: {value!r}") from exc

    if not dec.is_finite():
        raise InvalidAmountError("Amount must be a finite number.")

    if dec < Decimal("0") or (not allow_zero and dec == Decimal("0")):
        bound = "zero or greater" if allow_zero else "greater than zero"
        raise InvalidAmountError(f"Amount must be {bound}.")

    exponent = dec.as_tuple().exponent
    if isinstance(exponent, int) and exponent < -2:
        raise InvalidAmountError("Amount cannot have more than 2 decimal places.")

    return dec.quantize(QUANTIZE_CENT)


class BankingEngine:
    """Manages accounts via nested dictionaries and logs to a persistent ledger.

    Nested dictionary structure (`self.accounts`):
        {
            "<account_id>": {
                "profile": {
                    "holder_name": str,
                    "account_type": str,
                    "created_at": str,
                    "status": "ACTIVE" | "FROZEN",
                },
                "financials": {
                    "balance": Decimal,
                    "total_deposited": Decimal,
                    "total_withdrawn": Decimal,
                    "transaction_count": int,
                },
                "recent_transactions": list[dict[str, Any]],
            }
        }
    """

    def __init__(self, data_dir: str | Path = "data") -> None:
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.accounts_path = self.data_dir / "accounts.json"
        self.ledger_path = self.data_dir / "transaction_ledger.jsonl"

        self.accounts: dict[str, dict[str, Any]] = {}
        self._load_state()

    # ------------------------------------------------------------------
    # Persistence & Recovery
    # ------------------------------------------------------------------
    def _load_state(self) -> None:
        """Load account state from snapshot, or reconstruct from ledger if missing."""
        if self.accounts_path.exists():
            raw = json.loads(self.accounts_path.read_text(encoding="utf-8"))
            self.accounts = {
                acc_id: self._deserialize_account(payload)
                for acc_id, payload in raw.items()
            }
        elif self.ledger_path.exists():
            self.accounts = self._reconstruct_accounts_from_ledger()
            self._save_accounts_snapshot()

    @staticmethod
    def _serialize_account(account: dict[str, Any]) -> dict[str, Any]:
        """Convert Decimal fields in a nested account dict to strings for JSON."""
        fin = account["financials"]
        return {
            "profile": dict(account["profile"]),
            "financials": {
                "balance": str(fin["balance"]),
                "total_deposited": str(fin["total_deposited"]),
                "total_withdrawn": str(fin["total_withdrawn"]),
                "transaction_count": int(fin["transaction_count"]),
            },
            "recent_transactions": list(account["recent_transactions"]),
        }

    @staticmethod
    def _deserialize_account(payload: dict[str, Any]) -> dict[str, Any]:
        """Restore Decimal fields in a loaded nested account dict."""
        fin = payload["financials"]
        return {
            "profile": dict(payload["profile"]),
            "financials": {
                "balance": Decimal(fin["balance"]).quantize(QUANTIZE_CENT),
                "total_deposited": Decimal(fin["total_deposited"]).quantize(QUANTIZE_CENT),
                "total_withdrawn": Decimal(fin["total_withdrawn"]).quantize(QUANTIZE_CENT),
                "transaction_count": int(fin["transaction_count"]),
            },
            "recent_transactions": list(payload.get("recent_transactions", [])),
        }

    def _save_accounts_snapshot(self) -> None:
        """Atomically persist the nested accounts dictionary to disk."""
        serializable = {
            acc_id: self._serialize_account(account)
            for acc_id, account in self.accounts.items()
        }
        tmp_path = self.accounts_path.with_suffix(".json.tmp")
        tmp_path.write_text(json.dumps(serializable, indent=2), encoding="utf-8")
        os.replace(tmp_path, self.accounts_path)

    def _append_ledger_entry(self, entry: dict[str, Any]) -> None:
        """Append a single transaction record to the persistent ledger file."""
        line = json.dumps(entry, separators=(",", ":"))
        with self.ledger_path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
            handle.flush()
            os.fsync(handle.fileno())

    def _record_transaction(
        self,
        *,
        account_id: str,
        tx_type: str,
        amount: Decimal,
        balance_before: Decimal,
        balance_after: Decimal,
        status: str,
        note: str = "",
        counterparty_id: str | None = None,
    ) -> dict[str, Any]:
        """Build, append to disk, and cache a transaction log entry."""
        entry: dict[str, Any] = {
            "tx_id": f"TXN-{uuid4().hex[:10].upper()}",
            "timestamp": _now_iso(),
            "account_id": account_id,
            "type": tx_type,
            "amount": str(amount.quantize(QUANTIZE_CENT)),
            "balance_before": str(balance_before.quantize(QUANTIZE_CENT)),
            "balance_after": str(balance_after.quantize(QUANTIZE_CENT)),
            "status": status,
            "note": note.strip(),
        }
        if counterparty_id is not None:
            entry["counterparty_id"] = counterparty_id

        # Continuous append to the persistent ledger file first
        self._append_ledger_entry(entry)

        # Keep recent history inside the nested account dictionary
        recent = self.accounts[account_id]["recent_transactions"]
        recent.append(entry)
        if len(recent) > RECENT_TX_LIMIT:
            del recent[0 : len(recent) - RECENT_TX_LIMIT]

        return entry

    # ------------------------------------------------------------------
    # Internal Helpers
    # ------------------------------------------------------------------
    def _generate_account_id(self) -> str:
        """Generate the next sequential account ID such as ACC1001."""
        max_num = 1000
        for acc_id in self.accounts:
            if acc_id.startswith("ACC") and acc_id[3:].isdigit():
                max_num = max(max_num, int(acc_id[3:]))
        return f"ACC{max_num + 1}"

    def _require_account(self, account_id: str, *, require_active: bool = True) -> dict[str, Any]:
        """Fetch an account dict by ID, validating existence and status."""
        normalized_id = account_id.strip().upper()
        if normalized_id not in self.accounts:
            raise AccountNotFoundError(f"Account '{normalized_id}' was not found.")

        account = self.accounts[normalized_id]
        if require_active and account["profile"]["status"] != "ACTIVE":
            raise AccountInactiveError(
                f"Account '{normalized_id}' is {account['profile']['status']}."
            )
        return account

    @staticmethod
    def _new_account_dict(
        *,
        holder_name: str,
        account_type: str,
        created_at: str,
        status: str = "ACTIVE",
    ) -> dict[str, Any]:
        """Construct a fresh nested dictionary representing an account."""
        return {
            "profile": {
                "holder_name": holder_name,
                "account_type": account_type,
                "created_at": created_at,
                "status": status,
            },
            "financials": {
                "balance": Decimal("0.00"),
                "total_deposited": Decimal("0.00"),
                "total_withdrawn": Decimal("0.00"),
                "transaction_count": 0,
            },
            "recent_transactions": [],
        }

    # ------------------------------------------------------------------
    # Core Banking Operations
    # ------------------------------------------------------------------
    def create_account(
        self,
        holder_name: str,
        account_type: str = "Savings",
        initial_deposit: Decimal | int | float | str = "0.00",
        account_id: str | None = None,
    ) -> tuple[str, dict[str, Any]]:
        """Create a new bank account in the nested dictionary and log opening.

        Args:
            holder_name: Full name of the account holder.
            account_type: Account category (Savings, Checking, Business).
            initial_deposit: Starting deposit (0.00 or higher).
            account_id: Optional custom ID; auto-generated if omitted.

        Returns:
            Tuple of (account_id, opening ledger transaction entry).
        """
        clean_name = holder_name.strip()
        if not clean_name:
            raise BankingError("Account holder name cannot be empty.")

        normalized_type = account_type.strip().title()
        if normalized_type not in VALID_ACCOUNT_TYPES:
            raise BankingError(
                f"Invalid account type '{account_type}'. Choose from: {', '.join(VALID_ACCOUNT_TYPES)}."
            )

        deposit_amount = parse_amount(initial_deposit, allow_zero=True)

        if account_id is not None:
            new_id = account_id.strip().upper()
            if not new_id or not all(ch.isalnum() or ch in ("_", "-") for ch in new_id):
                raise BankingError(
                    "Account ID must contain only letters, numbers, '-' or '_'."
                )
            if new_id in self.accounts:
                raise AccountAlreadyExistsError(f"Account '{new_id}' already exists.")
        else:
            new_id = self._generate_account_id()

        created_at = _now_iso()
        self.accounts[new_id] = self._new_account_dict(
            holder_name=clean_name,
            account_type=normalized_type,
            created_at=created_at,
        )

        fin = self.accounts[new_id]["financials"]
        fin["balance"] = deposit_amount
        fin["total_deposited"] = deposit_amount
        fin["transaction_count"] = 1

        tx = self._record_transaction(
            account_id=new_id,
            tx_type="ACCOUNT_OPEN",
            amount=deposit_amount,
            balance_before=Decimal("0.00"),
            balance_after=deposit_amount,
            status="SUCCESS",
            note=f"Opened {normalized_type} account for {clean_name}",
        )
        self._save_accounts_snapshot()
        return new_id, tx

    def deposit(
        self,
        account_id: str,
        amount: Decimal | int | float | str,
        note: str = "Cash deposit",
    ) -> dict[str, Any]:
        """Credit funds to an active account and append to the persistent ledger."""
        normalized_id = account_id.strip().upper()
        account = self._require_account(normalized_id, require_active=True)
        amt = parse_amount(amount, allow_zero=False)

        fin = account["financials"]
        before = fin["balance"]
        after = (before + amt).quantize(QUANTIZE_CENT)

        fin["balance"] = after
        fin["total_deposited"] = (fin["total_deposited"] + amt).quantize(QUANTIZE_CENT)
        fin["transaction_count"] += 1

        tx = self._record_transaction(
            account_id=normalized_id,
            tx_type="DEPOSIT",
            amount=amt,
            balance_before=before,
            balance_after=after,
            status="SUCCESS",
            note=note,
        )
        self._save_accounts_snapshot()
        return tx

    def withdraw(
        self,
        account_id: str,
        amount: Decimal | int | float | str,
        note: str = "Cash withdrawal",
    ) -> dict[str, Any]:
        """Debit funds from an active account and append to the persistent ledger.

        Logs failed attempts (due to insufficient funds) to the ledger before
        raising InsufficientFundsError so audit history remains complete.
        """
        normalized_id = account_id.strip().upper()
        account = self._require_account(normalized_id, require_active=True)
        amt = parse_amount(amount, allow_zero=False)

        fin = account["financials"]
        before = fin["balance"]

        if amt > before:
            self._record_transaction(
                account_id=normalized_id,
                tx_type="WITHDRAWAL",
                amount=amt,
                balance_before=before,
                balance_after=before,
                status="FAILED_INSUFFICIENT_FUNDS",
                note=note,
            )
            self._save_accounts_snapshot()
            raise InsufficientFundsError(
                f"Insufficient funds in '{normalized_id}'. "
                f"Available: {before:.2f}, Requested: {amt:.2f}."
            )

        after = (before - amt).quantize(QUANTIZE_CENT)
        fin["balance"] = after
        fin["total_withdrawn"] = (fin["total_withdrawn"] + amt).quantize(QUANTIZE_CENT)
        fin["transaction_count"] += 1

        tx = self._record_transaction(
            account_id=normalized_id,
            tx_type="WITHDRAWAL",
            amount=amt,
            balance_before=before,
            balance_after=after,
            status="SUCCESS",
            note=note,
        )
        self._save_accounts_snapshot()
        return tx

    def transfer(
        self,
        from_account_id: str,
        to_account_id: str,
        amount: Decimal | int | float | str,
        note: str = "Account transfer",
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Transfer funds between two distinct active accounts."""
        src_id = from_account_id.strip().upper()
        dst_id = to_account_id.strip().upper()

        if src_id == dst_id:
            raise BankingError("Source and destination accounts must be different.")

        src_acc = self._require_account(src_id, require_active=True)
        dst_acc = self._require_account(dst_id, require_active=True)
        amt = parse_amount(amount, allow_zero=False)

        src_fin = src_acc["financials"]
        dst_fin = dst_acc["financials"]

        if amt > src_fin["balance"]:
            self._record_transaction(
                account_id=src_id,
                tx_type="TRANSFER_OUT",
                amount=amt,
                balance_before=src_fin["balance"],
                balance_after=src_fin["balance"],
                status="FAILED_INSUFFICIENT_FUNDS",
                note=note,
                counterparty_id=dst_id,
            )
            self._save_accounts_snapshot()
            raise InsufficientFundsError(
                f"Insufficient funds in '{src_id}'. "
                f"Available: {src_fin['balance']:.2f}, Requested: {amt:.2f}."
            )

        src_before = src_fin["balance"]
        src_after = (src_before - amt).quantize(QUANTIZE_CENT)
        src_fin["balance"] = src_after
        src_fin["total_withdrawn"] = (src_fin["total_withdrawn"] + amt).quantize(QUANTIZE_CENT)
        src_fin["transaction_count"] += 1

        dst_before = dst_fin["balance"]
        dst_after = (dst_before + amt).quantize(QUANTIZE_CENT)
        dst_fin["balance"] = dst_after
        dst_fin["total_deposited"] = (dst_fin["total_deposited"] + amt).quantize(QUANTIZE_CENT)
        dst_fin["transaction_count"] += 1

        debit_tx = self._record_transaction(
            account_id=src_id,
            tx_type="TRANSFER_OUT",
            amount=amt,
            balance_before=src_before,
            balance_after=src_after,
            status="SUCCESS",
            note=note,
            counterparty_id=dst_id,
        )
        credit_tx = self._record_transaction(
            account_id=dst_id,
            tx_type="TRANSFER_IN",
            amount=amt,
            balance_before=dst_before,
            balance_after=dst_after,
            status="SUCCESS",
            note=note,
            counterparty_id=src_id,
        )
        self._save_accounts_snapshot()
        return debit_tx, credit_tx

    def set_account_status(self, account_id: str, status: str) -> dict[str, Any]:
        """Freeze or reactivate an account and record the status change in the ledger."""
        normalized_id = account_id.strip().upper()
        account = self._require_account(normalized_id, require_active=False)

        normalized_status = status.strip().upper()
        if normalized_status not in ("ACTIVE", "FROZEN"):
            raise BankingError("Status must be 'ACTIVE' or 'FROZEN'.")

        account["profile"]["status"] = normalized_status
        balance = account["financials"]["balance"]

        tx = self._record_transaction(
            account_id=normalized_id,
            tx_type="STATUS_CHANGE",
            amount=Decimal("0.00"),
            balance_before=balance,
            balance_after=balance,
            status="SUCCESS",
            note=f"Account status changed to {normalized_status}",
        )
        self._save_accounts_snapshot()
        return tx

    # ------------------------------------------------------------------
    # Queries & Ledger Audit
    # ------------------------------------------------------------------
    def get_account(self, account_id: str) -> dict[str, Any]:
        """Return a deep-safe snapshot of a single account's nested dictionary."""
        normalized_id = account_id.strip().upper()
        account = self._require_account(normalized_id, require_active=False)
        return self._deserialize_account(self._serialize_account(account))

    def list_accounts(self) -> dict[str, dict[str, Any]]:
        """Return a copy of all accounts in the nested dictionary registry."""
        return {
            acc_id: self._deserialize_account(self._serialize_account(acc))
            for acc_id, acc in sorted(self.accounts.items())
        }

    def read_ledger(
        self,
        *,
        account_id: str | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        """Read transaction records from the persistent ledger file.

        Args:
            account_id: Optional filter for a specific account.
            limit: If given, return only the most recent `limit` matching entries.
        """
        if not self.ledger_path.exists():
            return []

        target_id = account_id.strip().upper() if account_id else None
        entries: list[dict[str, Any]] = []

        with self.ledger_path.open("r", encoding="utf-8") as handle:
            for line in handle:
                stripped = line.strip()
                if not stripped:
                    continue
                record = json.loads(stripped)
                if target_id and record.get("account_id") != target_id:
                    continue
                entries.append(record)

        if limit is not None and limit > 0:
            return entries[-limit:]
        return entries

    def _reconstruct_accounts_from_ledger(self) -> dict[str, dict[str, Any]]:
        """Rebuild the nested accounts dictionary by replaying the persistent ledger."""
        rebuilt: dict[str, dict[str, Any]] = {}

        for entry in self.read_ledger():
            acc_id = entry["account_id"]
            tx_type = entry["type"]
            status = entry["status"]
            amount = Decimal(entry["amount"]).quantize(QUANTIZE_CENT)

            if tx_type == "ACCOUNT_OPEN" and acc_id not in rebuilt:
                note = entry.get("note", "")
                account_type = "Savings"
                holder_name = acc_id
                if note.startswith("Opened ") and " account for " in note:
                    prefix, holder_name = note.split(" account for ", 1)
                    account_type = prefix.replace("Opened ", "", 1).strip() or "Savings"

                rebuilt[acc_id] = self._new_account_dict(
                    holder_name=holder_name,
                    account_type=account_type,
                    created_at=entry["timestamp"],
                )

            if acc_id not in rebuilt:
                continue

            acc = rebuilt[acc_id]
            fin = acc["financials"]

            if status == "SUCCESS":
                if tx_type in ("ACCOUNT_OPEN", "DEPOSIT", "TRANSFER_IN"):
                    fin["balance"] = (fin["balance"] + amount).quantize(QUANTIZE_CENT)
                    fin["total_deposited"] = (fin["total_deposited"] + amount).quantize(QUANTIZE_CENT)
                    fin["transaction_count"] += 1
                elif tx_type in ("WITHDRAWAL", "TRANSFER_OUT"):
                    fin["balance"] = (fin["balance"] - amount).quantize(QUANTIZE_CENT)
                    fin["total_withdrawn"] = (fin["total_withdrawn"] + amount).quantize(QUANTIZE_CENT)
                    fin["transaction_count"] += 1
                elif tx_type == "STATUS_CHANGE":
                    note = entry.get("note", "")
                    if "FROZEN" in note:
                        acc["profile"]["status"] = "FROZEN"
                    elif "ACTIVE" in note:
                        acc["profile"]["status"] = "ACTIVE"

            recent = acc["recent_transactions"]
            recent.append(entry)
            if len(recent) > RECENT_TX_LIMIT:
                del recent[0 : len(recent) - RECENT_TX_LIMIT]

        return rebuilt

    def verify_ledger_integrity(self) -> dict[str, Any]:
        """Reconcile in-memory nested dictionary balances against the persistent ledger.

        Returns:
            Dictionary summarizing whether every account matches the ledger replay,
            along with any discrepancies found.
        """
        replayed = self._reconstruct_accounts_from_ledger()
        discrepancies: list[str] = []

        all_ids = sorted(set(self.accounts.keys()) | set(replayed.keys()))
        for acc_id in all_ids:
            if acc_id not in self.accounts:
                discrepancies.append(f"{acc_id}: present in ledger but missing from active state.")
                continue
            if acc_id not in replayed:
                discrepancies.append(f"{acc_id}: present in active state but missing from ledger.")
                continue

            live_fin = self.accounts[acc_id]["financials"]
            rep_fin = replayed[acc_id]["financials"]
            for field in ("balance", "total_deposited", "total_withdrawn"):
                if live_fin[field] != rep_fin[field]:
                    discrepancies.append(
                        f"{acc_id}: {field} mismatch (state={live_fin[field]}, ledger={rep_fin[field]})."
                    )

        return {
            "is_valid": len(discrepancies) == 0,
            "accounts_checked": len(all_ids),
            "total_ledger_entries": len(self.read_ledger()),
            "discrepancies": discrepancies,
        }
