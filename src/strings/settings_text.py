"""The text of Project Settings and Settings. No Qt."""

PROJECT_SETTINGS_HEADING = "Project Settings"
PROJECT_SETTINGS_CLOSE = "Close"
RATE_CAPTION = "Sample rate:"
RATE_44100 = "44.1 kHz"
RATE_48000 = "48 kHz"
RATE_88200 = "88.2 kHz"
RATE_96000 = "96 kHz"
RATE_176400 = "176.4 kHz"
RATE_192000 = "192 kHz"
RATE_44100_TIP = "CD quality, and the rate of most music releases"
RATE_48000_TIP = "The usual rate for video and recording"
RATE_88200_TIP = "High resolution; builds take about twice as long"
RATE_96000_TIP = "High resolution; builds take about twice as long"
RATE_176400_TIP = "Very high resolution; builds take about four times as long and need much more memory"
RATE_192000_TIP = "Very high resolution; builds take about four times as long and need much more memory"
RESAMPLING_CAPTION = "Resampling quality:"
RESAMPLING_LOW = "Low"
RESAMPLING_MEDIUM = "Medium"
RESAMPLING_HIGH = "High"
RESAMPLING_EXACT = "Exact"
RESAMPLING_LOW_TIP = "Fast, but may leave a little audible residue when subtracting"
RESAMPLING_MEDIUM_TIP = "Fast, and nearly as precise as High"
RESAMPLING_HIGH_TIP = "Fast, and inaudibly different from Exact, but leaves out the top kHz below the Nyquist frequency"
RESAMPLING_EXACT_TIP = "Ideal band-limited resampling, exact to rounding; much slower"

SETTINGS_HEADING = "Preferences"
SETTINGS_CLOSE = "Close"
NEW_PROJECT_SETTINGS_HEADING = "New project default settings:"
MVSEP_SETTINGS_HEADING = "MVSEP:"
API_KEY_CAPTION = "API key:"
API_KEY_PLACEHOLDER = "Paste your key"
# The box's placeholder once a key is saved: {hint} is its last few characters, or empty for a short key
API_KEY_SAVED_PLACEHOLDER = "••••••••••••{hint}"
# Rich text: {link} opens a link to MVSEP's API key page and {end} closes it
API_KEY_HELP = ("Using MVSEP costs credits from your MVSEP account. Get your API key at "
                "{link}mvsep.com/user-api{end}.")
MVSEP_LOG_IN = "Log In"  # checks and saves the API key
MVSEP_LOG_OUT = "Log Out"  # forgets the saved API key; MVSEP's own site calls it logging out
API_KEY_CHECKING = "Checking your MVSEP account…"
ACCOUNT_DETAILS = "Logged in as {name}: {credits} credits. Premium is {premium}."
ACCOUNT_DETAILS_NO_NAME = "Logged in: {credits} credits. Premium is {premium}."
PREMIUM_ON = "on"
PREMIUM_OFF = "off; turn it on at mvsep.com to use MVSEP nodes"
ACCOUNT_UNCHECKED = "Couldn't check your MVSEP account: {reason}"
MVSEP_LOGGED_OUT = "Logged out of MVSEP."
KEY_STORE_FAILED = "Couldn't use your system's password store to keep the API key."
CACHE_LIMIT_CAPTION = "Cache size limit:"
CACHE_LIMIT_CHOICE = "{size} GB"
CACHE_NO_LIMIT = "No limit"
CACHE_HELP = ("MVSEP results are cached to reduce how many credits need to be spent. Once the cache is full, the "
              "oldest results are deleted.")
CACHE_OPEN_FOLDER = "Open Folder"
CACHE_CLEAR = "Clear…"
CACHE_LIMIT_CONFIRM = ("{count} saved MVSEP results ({size} GB) will go to the Recycle Bin. Using them again will cost "
                       "credits unless you restore them from there first.")
CACHE_LIMIT_CONFIRM_ONE = ("1 saved MVSEP result ({size} GB) will go to the Recycle Bin. Using it again will cost "
                           "credits unless you restore it from there first.")
CACHE_LIMIT_BUTTON = "Move to Recycle Bin"
CACHE_CLEAR_CONFIRM = ("All {count} saved MVSEP results ({size} GB) will go to the Recycle Bin. Using them again will "
                       "cost credits unless you restore them from there first.")
CACHE_CLEAR_CONFIRM_CREDITS = " MVSEP charged {credits} credits for them."  # appended to CACHE_CLEAR_CONFIRM
CACHE_CLEAR_BUTTON = "Move to Recycle Bin"
CACHE_EVICT_FAILED = ("{count} saved MVSEP results couldn't be moved to the Recycle Bin, so they're still saved. The "
                      "Recycle Bin may be turned off or too small for them.")
