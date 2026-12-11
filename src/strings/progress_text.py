"""The text of a running build: its progress, steps, log and errors. No Qt."""

PROGRESS_TITLE = "Building {name}"
STEP_COUNT = "Step {done}/{total}"
STEP_COUNT_ACTIVITY = "Step {done}/{total} · {activity}"  # {activity} is an ACTIVITY_ text: what the build waits on
ACTIVITY_READING = "reading files"
ACTIVITY_PROCESSING = "processing"
ACTIVITY_WRITING = "writing files"
ACTIVITY_UPLOAD = "uploading to MVSEP"
ACTIVITY_QUEUED = "in MVSEP's queue"
ACTIVITY_QUEUE_POSITION = "in MVSEP's queue (#{position})"
ACTIVITY_MVSEP_PROCESSING = "MVSEP is processing"
ACTIVITY_DOWNLOAD = "downloading from MVSEP"
STARTING = "Starting…"
OPEN_FOLDER = "Open Folder"
DONE = "Done"
CANCELLED = "Cancelled"
BUILD_FAILED = "Build failed"
CANCELLING = "Cancelling after this step…"

STEP_LOAD = "Loading {file}"
STEP_RESAMPLE = "Resampling {file} from {rate} Hz to {target} Hz ({method})"
METHOD_SOXR = "soxr, {quality} quality"  # {quality} is a RESAMPLING_ label, lower-cased: "soxr, high quality"
METHOD_EXACT = "exact"
STEP_SPLIT = "Splitting {source} into center and side"
STEP_INVERT = "Inverting {source}"
STEP_SWAP = "Swapping the channels of {source}"
STEP_COPY_CHANNEL = "Copying the {channel} channel of {source} to both channels"  # {channel} is CHANNEL_LEFT/RIGHT
STEP_MONO = "Mixing {source} down to mono"
STEP_REROUTE = "Rerouting the channels of {source}"  # a Map Channels node taking Mono on one side only
STEP_MIX = "Mixing {sources}"
STEP_GAIN = "Changing the level of {source} by {gain} dB"  # {gain} is signed: "+3", "−6"
STEP_PAN = "Panning {source} {pan}"  # {pan} is PAN_LEFT or PAN_RIGHT
STEP_ALIGN = "Aligning {source} to {reference}"
STEP_SUBTRACT = "Subtracting {minus} from {source}"  # {minus} names several as a Mix of them: "Vocals + Drums"
STEP_MATCH = "Matching the level of {source} to {reference}"
STEP_EQ_MATCH = "Matching the EQ of {source} to {reference}"
STEP_DYNAMICS_MATCH = "Matching the dynamics of {source} to {reference}"
STEP_PREPARE = "Preparing {file}"
STEP_PREPARE_RESAMPLE = "Preparing {file}, resampled from {rate} Hz to {target} Hz ({method})"
STEP_LEVELS = "Checking levels"
STEP_WRITE = "Writing {file}"
STEP_SEND = "Preparing {source} for MVSEP ({model})"
STEP_RESUME = "Picking up the earlier MVSEP job for {source}"  # started by a build that didn't finish
STEP_COLLECT = "Waiting for MVSEP's result for {source}"
STEP_WAITING_MVSEP = "Waiting for MVSEP's results"  # for whichever of several results comes first
STEP_CACHED = "Loading the saved MVSEP result for {source}"
SOURCE_OUTPUT = "{source} {port}"  # a split's output, as a source: "Song center"
SOURCE_INVERTED = "{source} inverted"  # an Invert's output, as a source: "Song inverted"
# A Map Channels node's output, as a source: "Song channels swapped", "Song left channel", "Song mono", and with Mono
# on one side only, "Song channels rerouted". Left as it is, it's named after its source.
SOURCE_SWAPPED = "{source} channels swapped"
SOURCE_CHANNEL = "{source} {channel} channel"  # {channel} is CHANNEL_LEFT or CHANNEL_RIGHT
SOURCE_MONO = "{source} mono"
SOURCE_REROUTED = "{source} channels rerouted"
CHANNEL_LEFT = "left"
CHANNEL_RIGHT = "right"
SOURCE_GAIN = "{source} {gain} dB"  # a Gain's output, as a source: "Vocals −6 dB", "Vocals +2.5 dB"
SOURCE_PAN = "{source} panned {pan}"  # a Pan's output, as a source: "Vocals panned 30% left", "Vocals panned center"
PAN_LEFT = "{percent}% left"
PAN_RIGHT = "{percent}% right"
PAN_CENTER = "center"
SOURCE_ALIGNED = "{source} aligned"  # a stem a Match Stems to Mix node aligned, as a source: "Vocals aligned"
# A Match Stems to Mix node's residual, as a source, built up from its stems: "Song − Vocals − Drums", and past
# MIX_NAMED_SOURCES of them, "Song − Vocals − 3 more".
SOURCE_SUBTRACTED = "{source} − {minus}"
SUBTRACT_MORE = "{source} − {count} more"
SOURCE_MATCHED = "{source} level matched"  # a Match Level's output, as a source: "Vocals level matched"
SOURCE_EQ_MATCHED = "{source} EQ matched"  # a Match EQ's output, as a source: "Instrumental EQ matched"
SOURCE_DYNAMICS_MATCHED = "{source} dynamics matched"  # a Match Dynamics' output, as a source
SOURCE_MASTERING_MATCHED = "{source} mastering matched"  # a Match Mastering's, with both its parts checked
# A Mix's output, as a source, built up from its sources: "Drums + Bass", and past MIX_NAMED_SOURCES of them,
# "Drums + Bass + 4 more".
MIX_ADDED = "{mix} + {source}"
MIX_MORE = "{mix} + {count} more"

LOG_MONO = "{file} is mono; using it on both channels."
LOG_SLOW = "This step may take several minutes."  # logged as a step known to be slow starts
LOG_DRIFT_UNSURE = ("Couldn't measure the clock drift of {source} against {reference}, so it was aligned without "
                    "correcting drift.")
LOG_TURNED_DOWN = "Turned every file down by {db} dB."  # {db}: "3", "2.5"
LOG_LEFT_CLIPPING = "Left {files} to clip."  # {files}: "Vocals.wav", "Vocals.wav and Drums.wav", "3 files"
LOG_LEFT_LOUD = "Left {files} peaking above 0 dBFS."  # for 32-bit float files, which keep the peaks
FILES_COUNT = "{count} files"
FILES_TWO = "{first} and {second}"
LOG_ALIGN_SAVED = "Used the alignment of {source} to {reference} that an earlier build found."
LOG_ALIGN_LATER = "Moved {source} later by {samples} ({ms:.3f} ms)."
LOG_ALIGN_EARLIER = "Moved {source} earlier by {samples} ({ms:.3f} ms)."
LOG_ALIGN_ALREADY = "{source} already lines up with {reference}."
LOG_ALIGN_FASTER = "Sped {source} up by {ppm:.3f} ppm to match the clock of {reference}."
LOG_ALIGN_SLOWER = "Slowed {source} down by {ppm:.3f} ppm to match the clock of {reference}."
LOG_ALIGN_MIDDLE_LATER = "Moved the middle of {source} later by {samples} ({ms:.3f} ms)."
LOG_ALIGN_MIDDLE_EARLIER = "Moved the middle of {source} earlier by {samples} ({ms:.3f} ms)."
LOG_ALIGN_ONE_SAMPLE = "1 sample"
LOG_ALIGN_SAMPLES = "{count} samples"
LOG_ALIGN_INVERTED = "Inverted {source} to match the polarity of {reference}."
LOG_ALIGN_OPPOSITE = "{source} has the opposite polarity to {reference}; left as it is."
# {time}: where in the mix, "1:23.456"
LOG_CUT_REMOVED = "Cut {samples} ({ms:.3f} ms) out of {source} at {time}."
LOG_CUT_ADDED = "Added {samples} ({ms:.3f} ms) of silence to {source} at {time}."
LOG_NO_CUTS = "Found no cuts in {source}."
LOG_ALIGN_NOTHING_IN_COMMON = "{source} has nothing in common with {reference}, so it was left as it is."
LOG_MATCH = "Changed the level of {source} by {gain} dB to match {reference}."  # {gain}: "+0.42", "−1.30"
LOG_LOUDNESS_MATCH = ("Changed the level of {source} by {gain} dB to match the loudness of {reference} ({loudness} "
                      "LUFS).")  # {gain} as LOG_MATCH's, {loudness} "−14.2"
LOG_MATCH_OPPOSITE = "{source} has the opposite polarity to {reference}; left as it is."
LOG_MATCH_NOTHING_IN_COMMON = ("{source} is silent or has nothing in common with {reference}, so its level was left as "
                               "it is.")
# A Match EQ's: {gain}, {boost} and {cut} are signed dB ("+1.20", "−3.4"), {boost_at} and {cut_at} FREQUENCY_ texts
LOG_EQ_MATCH = ("Matched the EQ of {source} to {reference}: {gain} dB overall, up to {boost} dB near {boost_at} and "
                "down to {cut} dB near {cut_at}.")
LOG_EQ_MATCH_FLAT = "Changed the level of {source} by {gain} dB to match {reference}; its EQ already matched."
FREQUENCY_HZ = "{hz} Hz"  # "60 Hz"
FREQUENCY_KHZ = "{khz} kHz"  # "9.2 kHz"
LOG_EQ_LIMITED = "Limited some boosts to {limit} dB, where {source} is much quieter than {reference}."
LOG_EQ_UNALIGNED = ("{source} and {reference} have little in common, so the phase may not match well. Are they "
                    "aligned?")
LOG_EITHER_SILENT = "{source} or {reference} is silent, so {source} was left as it is."  # a Match node's
# A Match Dynamics': {drive}, {ceiling}, {loudness} and {gain} are signed dB ("+6.2", "−0.3"), {limit} and {clip} dB
LOG_DYNAMICS_MATCH = ("Matched the dynamics of {source} to {reference}: {drive} dB of drive, peaks at {ceiling} dB, "
                      "up to {limit} dB of limiting and {clip} dB of clipping; its loud parts are {loudness} dB "
                      "louder.")
LOG_DYNAMICS_UNLIMITED = ("{reference} doesn't look more limited than {source}, so {source} was only brought to its "
                          "peak level ({gain} dB).")
LOG_UPLOADING ="Uploading {source} to MVSEP ({model}, {size} MB)…"
LOG_UPLOAD_PROGRESS = "Uploaded {percent}% of {source}…"
LOG_UPLOADED = "Uploaded {source}."
LOG_QUEUED = "{source} is number {position} in MVSEP's queue."
LOG_MVSEP_PROCESSING = "MVSEP is processing {source}…"
LOG_MVSEP_PROCESSED = "MVSEP processed {source}."
LOG_MVSEP_SAME_AUDIO = "{source} is the same audio MVSEP processed before. Using that result instead of sending it."
LOG_DOWNLOADING = "Downloading output {number} of {count} for {source} ({output})…"
LOG_DOWNLOAD_PROGRESS = "Downloaded {percent}% of {source} ({output})…"
LOG_DOWNLOADED = "Downloaded MVSEP's result for {source}: {stems}."
LOG_MORE_OUTPUTS = ("MVSEP also returned outputs of {source} that its node didn't list: {stems}. The node gets them "
                    "once the build ends.")
LOG_NOT_FLOAT = ("MVSEP sent the {stem} output for {source} as {subtype} rather than 32-bit float, so its loudest "
                 "peaks may be clipped.")
LOG_CHARGED = "MVSEP charged {credits} credits for {source}."
LOG_CHARGED_ONE = "MVSEP charged 1 credit for {source}."
LOG_NOT_FINITE = "The {stem} output MVSEP sent for {source} had samples that weren't numbers, which are now silent."
LOG_EVICTED = ("Moved {count} saved MVSEP results used longest ago ({size} GB) to the Recycle Bin, to stay within the "
               "{limit} GB limit in Preferences.")
LOG_EVICTED_ONE = ("Moved the saved MVSEP result used longest ago ({size} GB) to the Recycle Bin, to stay within the "
                   "{limit} GB limit in Preferences.")
LOG_EVICT_FAILED = ("{count} saved MVSEP results couldn't be moved to the Recycle Bin to stay within the limit in "
                    "Preferences, so they're still saved. The Recycle Bin may be turned off or too small for them.")
LOG_LOW_DISK = ("Your drive has only {free} GB free. The MVSEP cache takes {size} GB of it; you can lower its "
                "size limit in Preferences.")
LOG_MVSEP_LEFT_RUNNING = ("MVSEP is still processing {source}. The next build will use its result, at no further "
                          "cost.")
LOG_CANCELLED = "Cancelled. No files were written."
LOG_DONE = "Done."  # starts the last line of a build that finished; only it is green
LOG_DONE_ONE = LOG_DONE + " Wrote 1 file to {folder}."
LOG_DONE_MANY = LOG_DONE + " Wrote {count} files to {folder}."
CANT_WRITE_FILE = "Couldn't write {file}: {reason}."
CANT_ENCODE = "Couldn't encode {file}: {reason}."

CANT_WRITE_FOLDER = "Couldn't write to the export folder: {reason}."
NO_MEMORY_LOAD = "There isn't enough memory to load {file}."
NO_MEMORY_RESAMPLE = "There isn't enough memory to resample {file}."
NO_MEMORY_SPLIT = "There isn't enough memory to split {source}."
NO_MEMORY_INVERT = "There isn't enough memory to invert {source}."
NO_MEMORY_CHANNELS = "There isn't enough memory to change the channels of {source}."
NO_MEMORY_GAIN = "There isn't enough memory to change the level of {source}."
NO_MEMORY_PAN = "There isn't enough memory to pan {source}."
NO_MEMORY_MIX = "There isn't enough memory to mix {sources}."
NO_MEMORY_EQ_MATCH = "There isn't enough memory to match the EQ of {source}."
NO_MEMORY_DYNAMICS_MATCH = "There isn't enough memory to match the dynamics of {source}."
NO_MEMORY_ALIGN = "There isn't enough memory to align {source}."
NO_MEMORY_SUBTRACT = "There isn't enough memory to subtract {minus} from {source}."
NO_MEMORY_MATCH = "There isn't enough memory to match the level of {source}."
MVSEP_LONGER_THAN_CONFIRMED = ("{source} turned out longer than expected: processing it would cost {credits} "
                               "credits, more than the {confirmed} confirmed. Nothing was sent; build again to "
                               "confirm the new cost.")
MVSEP_FAILED = "MVSEP couldn't process {source}: {reason}"
MVSEP_RESULT_GONE = "MVSEP no longer has its result for {source}."
MVSEP_EVICTED_GONE = ("The saved MVSEP result for {source} was moved to the Recycle Bin on {date}, and MVSEP no "
                      "longer has it. Restore it from the Recycle Bin to use it again for free, or build again to "
                      "pay for it again.")
MVSEP_NO_AUDIO = "MVSEP's result for {source} has no WAV files."
MVSEP_UNREADABLE = "The {stem} output MVSEP sent for {source} can't be read."
MVSEP_RESULT_MISSING = "The saved MVSEP result for {source} can no longer be found."
MVSEP_OUTPUT_MISSING = "MVSEP's result for {source} has no {output} output. It has: {outputs}."
CANT_WRITE_TEMP = "Couldn't write {source} to a temporary file to send to MVSEP: {reason}."
MVSEP_NO_REASON = "MVSEP gave no reason"
NO_MEMORY_WRITE = "There isn't enough memory to write {file}."
NO_MEMORY_COLLECT = "There isn't enough memory to load MVSEP's result for {source}."
NO_MEMORY_BUILD = "There isn't enough memory to finish the build."
