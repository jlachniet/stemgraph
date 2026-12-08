"""MVSEP's errors, and the text of confirming what a build costs. No Qt."""

# No connection, an error status, or a reply stemgraph doesn't understand
MVSEP_UNREACHABLE = "Unable to reach MVSEP."
MVSEP_BAD_KEY = "Invalid MVSEP API key, update it in Preferences."
MVSEP_REFUSED = "MVSEP refused: {reason}"
MVSEP_MAYBE_CHARGED = ("The connection to MVSEP was lost after the audio was sent, so it may have started processing "
                       "it and charged for it. Check your history at mvsep.com.")
MVSEP_DOWNLOAD_GONE = "MVSEP no longer has the result files."

PAID_TITLE = "Confirm MVSEP Credits"
PAID_INTRO = "This build uses MVSEP, which costs credits from your MVSEP account:"
PAID_AUDIO = "Audio"
PAID_MODEL = "Model"
PAID_LENGTH = "Length"
PAID_CREDITS = "Credits"
PAID_LENGTH_VALUE = "{minutes}:{seconds:02d}"
PAID_ALREADY_PAID = "already paid"  # an MVSEP job an earlier build started, picked up again
PAID_AT_MOST = "up to {value}"  # a length or cost that may turn out lower, as after an alignment
PAID_TOTAL = "Total: {credits} credits (approximately {money})"
PAID_TOTAL_ONE = "Total: 1 credit (approximately {money})"
PAID_TOTAL_AT_MOST = "Total: up to {credits} credits (approximately {money})"
PAID_TOTAL_AT_MOST_ONE = "Total: up to 1 credit (approximately {money})"
PAID_UPLOAD = "Your audio will be uploaded to MVSEP."
PAID_CHECKING = "Checking your MVSEP account…"
PAID_BALANCE = "Your MVSEP balance: {credits} credits."
PAID_PREMIUM_OFF = "Premium is off for your MVSEP account. Turn premium on at mvsep.com, then try again."
PAID_NOT_ENOUGH = "Your MVSEP account has insufficient credits ({credits})."
PAID_RETRY = "Try Again"
PAID_BUTTON = "Pay and Build"
PAID_BUTTON_WAIT = "Pay and Build ({seconds})"
