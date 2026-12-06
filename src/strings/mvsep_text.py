"""MVSEP's errors, and the text of confirming what a build costs. No Qt."""

MVSEP_UNREACHABLE = "Couldn't connect to MVSEP. Check your internet connection."
MVSEP_UNAVAILABLE = "MVSEP is unavailable at the moment (error {status}). Try again later."
MVSEP_BAD_REPLY = "MVSEP sent a reply stemgraph doesn't understand."
MVSEP_BAD_KEY = "MVSEP didn't accept your API key. Get your current key at {url} and enter it in Preferences."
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
PAID_AT_MOST = "up to {value}"  # a length or cost that may turn out lower, as after an Align
PAID_TOTAL = "Total: {credits} credits (approximately {money})"
PAID_TOTAL_ONE = "Total: 1 credit (approximately {money})"
PAID_TOTAL_AT_MOST = "Total: up to {credits} credits (approximately {money})"
PAID_TOTAL_AT_MOST_ONE = "Total: up to 1 credit (approximately {money})"
PAID_AT_MOST_NOTE = ('Aligning can make audio longer, by as much as only the build finds out, so "up to" is the most '
                     "it can cost. MVSEP charges for the length the audio turns out to be.")
PAID_UPLOAD = "Your audio will be uploaded to MVSEP."
PAID_EVICTED = ("{source} was processed this way before, but the result was moved to the Recycle Bin on {date} to "
                "stay within the size limit in Preferences. Restore it from there to use it again for free.")
PAID_CHECKING = "Checking your MVSEP account…"
PAID_BALANCE = "Your MVSEP balance: {credits} credits."
PAID_PREMIUM_OFF = ("Premium is off in your MVSEP account, so MVSEP wouldn't use your credits and would send 16-bit "
                    "files. Turn premium on at mvsep.com, then try again.")
PAID_NOT_ENOUGH = ("Your MVSEP balance is {credits} credits, less than this build costs. Buy credits at "
                   "mvsep.com, then try again.")
PAID_RETRY = "Try Again"
PAID_BUTTON = "Pay and Build"
PAID_BUTTON_WAIT = "Pay and Build ({seconds})"
