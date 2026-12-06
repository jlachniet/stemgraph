"""Confirming what a build's MVSEP jobs cost before it runs."""

import math
from collections.abc import Callable
from decimal import ROUND_HALF_UP, Decimal

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QGridLayout, QLabel, QVBoxLayout

from building.plan import Plan
from separation.mvsep import models, mvsep, web
from strings import mvsep_text
from tasks import Task
from theme import PAID

COUNTDOWN = 3  # seconds "Pay and Build" stays disabled once the account has been checked
MARGIN = 16
COLUMN_GAP = 24


def dollars(value: Decimal) -> str:
    """"$1.40", to the nearest cent."""
    return f"${value.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)}"


def length_text(seconds: float) -> str:
    total = math.ceil(seconds)
    return mvsep_text.PAID_LENGTH_VALUE.format(minutes=total // 60, seconds=total % 60)


def total_text(credits: int, exact: bool = True) -> str:
    """What a build costs in credits, or at most if not `exact`, and about what that is in US dollars (at
    mvsep_models.CREDIT_PRICE)."""
    money = dollars(credits * models.CREDIT_PRICE)
    if credits == 1:
        return (mvsep_text.PAID_TOTAL_ONE if exact else mvsep_text.PAID_TOTAL_AT_MOST_ONE).format(money=money)
    return (mvsep_text.PAID_TOTAL if exact else mvsep_text.PAID_TOTAL_AT_MOST).format(credits=credits, money=money)


def at_most(text: str, exact: bool) -> str:
    """`text`, a length or a cost, marked as the most it can be unless `exact`."""
    return text if exact else mvsep_text.PAID_AT_MOST.format(value=text)


class PaidDialog(QDialog):
    """Lists the MVSEP jobs a build pays for and what they cost, checks the account can pay, then lets
    "Pay and Build" be clicked once a short countdown has passed. Cancel is the default."""

    def __init__(self, parent, plan: Plan, token: str,
                 check_account: Callable[[], mvsep.Account] | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(mvsep_text.PAID_TITLE)
        self.plan = plan
        self.check_account = check_account or (lambda: mvsep.account(token))
        self.task: Task | None = None
        self.remaining = 0

        layout = QVBoxLayout(self)
        layout.setContentsMargins(MARGIN, MARGIN, MARGIN, MARGIN)
        layout.setSpacing(MARGIN)
        layout.addWidget(QLabel(mvsep_text.PAID_INTRO))
        layout.addLayout(self._table())
        # Only jobs still to pay for decide whether the total is exact: one already paid adds nothing to it.
        exact = all(job.exact for job in plan.paid if not job.resumed)
        self.total = QLabel(total_text(plan.credits, exact))
        self.total.setWordWrap(True)
        font = self.total.font()
        font.setBold(True)
        self.total.setFont(font)
        layout.addWidget(self.total)
        self.note = None
        if not exact:
            self.note = QLabel(mvsep_text.PAID_AT_MOST_NOTE)
            self.note.setWordWrap(True)
            layout.addWidget(self.note)
        for job in plan.paid:
            if job.evicted and not job.resumed:
                evicted = QLabel(mvsep_text.PAID_EVICTED.format(source=job.source, date=job.evicted[:10]))
                evicted.setWordWrap(True)
                evicted.setTextFormat(Qt.PlainText)
                layout.addWidget(evicted)
        layout.addWidget(QLabel(mvsep_text.PAID_UPLOAD))
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.PlainText)
        layout.addWidget(self.status)

        self.buttons = QDialogButtonBox()
        self.retry_button = self.buttons.addButton(mvsep_text.PAID_RETRY, QDialogButtonBox.ActionRole)
        self.retry_button.clicked.connect(self.start_check)
        self.pay_button = self.buttons.addButton(mvsep_text.PAID_BUTTON, QDialogButtonBox.AcceptRole)
        self.pay_button.setAutoDefault(False)
        self.pay_button.clicked.connect(self.accept)
        self.cancel_button = self.buttons.addButton(QDialogButtonBox.Cancel)
        self.cancel_button.clicked.connect(self.reject)
        self.cancel_button.setDefault(True)
        layout.addWidget(self.buttons)

        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._tick)
        self.setMinimumWidth(520)
        self.start_check()

    def _table(self) -> QGridLayout:
        grid = QGridLayout()
        grid.setHorizontalSpacing(COLUMN_GAP)
        grid.setVerticalSpacing(4)
        headers = (mvsep_text.PAID_AUDIO, mvsep_text.PAID_MODEL, mvsep_text.PAID_LENGTH, mvsep_text.PAID_CREDITS)
        for column, text in enumerate(headers):
            label = QLabel(text)
            font = label.font()
            font.setBold(True)
            label.setFont(font)
            grid.addWidget(label, 0, column, Qt.AlignRight if column >= 2 else Qt.AlignLeft)
        for row, job in enumerate(self.plan.paid, start=1):
            credits = mvsep_text.PAID_ALREADY_PAID if job.resumed else at_most(str(job.credits), job.exact)
            length = at_most(length_text(job.seconds), job.exact)
            for column, text in enumerate((job.source, job.model, length, credits)):
                label = QLabel(text)
                label.setTextFormat(Qt.PlainText)
                grid.addWidget(label, row, column, Qt.AlignRight if column >= 2 else Qt.AlignLeft)
        grid.setColumnStretch(1, 1)
        return grid

    def start_check(self) -> None:
        """Check the account, in the background."""
        self.timer.stop()
        self.pay_button.setEnabled(False)
        self.pay_button.setText(mvsep_text.PAID_BUTTON)
        self.retry_button.hide()
        self._show_status(mvsep_text.PAID_CHECKING)
        self.task = Task(self.check_account)
        self.task.finished.connect(self._checked)
        self.task.start()

    def _show_status(self, text: str, problem: bool = False) -> None:
        self.status.setText(text)
        self.status.setStyleSheet(f"color: {PAID.name()};" if problem else "")
        if self.isVisible():
            self.adjustSize()  # a message that wraps gets the room it needs

    def _blocked(self, text: str, retry: bool = True) -> None:
        self._show_status(text, problem=True)
        self.retry_button.setVisible(retry)

    def _checked(self, result, error) -> None:
        self.task = None
        if error is not None:
            if isinstance(error, web.AuthError):
                self._blocked(mvsep_text.MVSEP_BAD_KEY.format(url=web.KEY_URL), retry=False)
            else:
                self._blocked(str(error) or mvsep_text.MVSEP_UNREACHABLE)
            return
        account = result
        if not account.premium:
            self._blocked(mvsep_text.PAID_PREMIUM_OFF)
        elif account.credits < self.plan.credits:
            self._blocked(mvsep_text.PAID_NOT_ENOUGH.format(credits=account.credits))
        else:
            self._show_status(mvsep_text.PAID_BALANCE.format(credits=account.credits))
            self.remaining = COUNTDOWN
            self._show_countdown()
            self.timer.start()

    def _tick(self) -> None:
        if not self.timer.isActive():  # only counting down after a check that passed
            return
        self.remaining -= 1
        self._show_countdown()

    def _show_countdown(self) -> None:
        if self.remaining > 0:
            self.pay_button.setText(mvsep_text.PAID_BUTTON_WAIT.format(seconds=self.remaining))
            self.pay_button.setEnabled(False)
        else:
            self.timer.stop()
            self.pay_button.setText(mvsep_text.PAID_BUTTON)
            self.pay_button.setEnabled(True)


def confirm(parent, plan: Plan, token: str) -> bool:
    """Ask to pay for a build's MVSEP jobs. True means go ahead."""
    return PaidDialog(parent, plan, token).exec() == QDialog.Accepted
