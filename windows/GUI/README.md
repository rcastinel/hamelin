# Closed-loop experiment GUI

3 processes are handling the task.

A first process is grabbing the camera frames and writing them to a shared memory.

Another process is handling the inference and decision, as well as the feedback action triggering
(**closed-loop** process: DLC-Live -> decision rule -> action rules -> orders). The orders are executed
by a **devices** process that runs the device drivers, so a slow or crashing driver never delays the
inference. A **recorder** process writes every frame to disk, without overlay or pause, with the
timestamp taken as soon as the frame is available (after `retrieve()`:
with DirectShow, `grab()` does not wait for the frame, `retrieve()` does).

A last one is handling the GUI, exposing the live stream and ongoing signals (curves band).

## Run

```
pip install -r requirements.txt
python main.py          # real cameras
python main.py --fake   # adds a simulated camera and model, to test without hardware
```

For the closed loop, run the app in the DLC-Live environment (it needs `dlclive` and `torch`).
Keep a single OpenCV package: if `dlclive` installed `opencv-python`, uninstall it and keep
`opencv-contrib-python`. The STG5 driver needs `pythonnet` and McsUsbNet.dll.

Python 3.12+ (Windows is the target; it also runs on macOS / Linux).

## Layout

```
main.py                         entry point
config.py                       all tunable constants (ring size, codec, colors...)

camera/                         everything that touches a camera
  cameraProtocol.py             the Camera interface (getFrame, get/set property, setFormat...)
  usbCameraInterface.py         UsbCamera: OpenCV, DirectShow on Windows
  fakeCamera.py                 simulated camera (exposure limits fps, gain adds noise)
  cameraProperties.py           list of UVC settings exposed by OpenCV
  cameraDiscovery.py            list available cameras (names if `pygrabber` is installed)

ipc/sharedRing.py               ring buffer of frames in shared memory (1 writer, n readers)

processes/                      what runs outside the GUI process
  acquisitionProcess.py         wait for the frame -> perf_counter_ns -> ring ; applies settings
  recorderProcess.py            reads EVERY frame from the ring and records it
  videoRecording.py             one recording: video + timestamps.csv + summary
  processManager.py             GUI side: starts/stops processes, relays their events
  latencyTestProcess.py         camera latency test (Arduino + LED), in its own process
  latencyTestLog.py             raw results of the latency test (CSV, images, summary)
  endToEndTestProcess.py        end-to-end latency test: drives the Arduino, reads all frames
  priority.py                   process priorities (config.PROCESS_PRIORITY, needs psutil)
  closedLoopProcess.py          latest frame -> pose -> decision -> rules -> orders (+ logs)
  deviceProcess.py              runs the drivers: fast orders, requests from the GUI, states (+ log)

inference/poseEstimators.py     DLC-Live (exported PyTorch .pt) or a fake model for tests

closedloop/                     pure logic, no GUI, no hardware (testable, replayable)
  expressions.py                decision / reference expressions, parsed safely (no eval)
  oneEuro.py                    One-Euro filter on marker positions
  decision.py                   decision rule + zone membership (hysteresis, uncertainty)
  rules.py                      action rules: single shot, auto re-arm, continuous, cooldown, delay
  engine.py                     the whole chain for one frame

devices/
  driverApi.py                  what a driver provides (one .py file per device, class Driver)
  drivers/stg5.py               MCS STG5 through McsUsbNet.dll (pythonnet)
  drivers/fakeStimulator.py     simulated device for tests

calibration/                    ChArUco / chessboard calibration (from calib_camera.py)
  targets.py, intrinsics.py (K, D), arena.py (homography H, PixelToCm)

core/                           data and logic, no GUI code
  appState.py                   everything set in the GUI + its JSON content
  models.py                     Area (polygon or circle), Animal, LabelValue
  areaGeometry.py               areas: automatic detour (no overlap), circles corrected by the calibration
  session.py                    unique session folder + JSON snapshot
  recordingController.py        start/stop a recording, complete session.json at the end
  eventBus.py, jsonStore.py

gui/
  mainWindow.py                 the frontend2.py layout, every button wired
  videoView.py                  central panel: shows frames, converts clicks to image pixels
  overlays.py                   Live / Recording labels, histogram, areas...
  pointPicker.py                click points on the image (areas, arena points)
  signalBand.py                 real-time curves band (decision, rule outputs, device states)
  widgets.py                    Popup base class, editable rows, Save/Load JSON buttons
  dialogs/                      one file per popup

arduino/latency_test/           sketch for both latency tests (LED 13, A0, serial 115200)
```

## How the pieces talk

```
GUI process ──commands──> acquisition process ──frames──> shared ring buffer
            ──commands──> recorder process    <──reads───────┘
GUI process ──commands──> closed-loop process ──"fire" (fast Pipe)──> devices process
                          (woken by the camera at each new frame, takes the latest one)
GUI process <──requests / replies (Pipe)──> devices process
all processes ──events──> one Queue ──> ProcessManager.poll() ──> EventBus ──> popups
```

Only frame numbers and small dicts go through queues; images stay in shared memory.
The GUI always shows the *latest* frame (it may skip some); the recorder reads them *all*
in order and logs any frame it could not read in time as dropped.

## Changing an interface later

* **Another camera** (Optitrack, Basler...): write a class following `camera/cameraProtocol.py`
  and pass its factory to `ProcessManager.openCamera()` (see `cameraSelectDialog.py`).
* **Another pose model**: add a class to `inference/poseEstimators.py` (`init`, `getPose`).
* **Another device**: write one `.py` file with a `Driver` class (see `devices/driverApi.py`) and
  choose it in "Select devices". Its actions, parameters and states appear in the rules by
  themselves; its `test_*` methods become test buttons in "Select devices".
* **Another GUI toolkit**: `core/`, `processes/`, `camera/`, `calibration/` do not import tkinter.

## Camera latency test

Calibration > "Camera latency test…". Upload `arduino/latency_test/latency_test.ino`, point the
camera at LED 13, choose the serial port, click the LED on the image, then Run:

1. serial ping-pong (`P` -> `P`): round-trip time of the serial link;
2. N trials at random moments: `L` lights the LED; the first frame **available** after the
   send and whose LED zone is brighter than the noise gives `send -> frame`.

Both times come from `perf_counter_ns`, shared by all processes. `LED -> frame` subtracts half
the median ping-pong round trip.

## End-to-end latency test

Calibration > "Run end-to-end latency test…". Measures the real delay between an event (LED 13
switching on) and the action of a rule, through the usual path: camera, model, filter, decision,
zones, rules (hysteresis, entry delay), devices process, driver. Needs the camera, a loaded model,
connected devices and at least one ticked action. Same sketch as the camera test.

* Each trial is driven by the Arduino (`E` = rising edge only, `S` = also record A0): it waits a
  random delay, lights the LED for a given time, sends `!` at once, measures A0, then sends its
  times (`R ...`) and, in `S` mode, the signal (`D ...`, up to 1200 points of 8 bits: Uno RAM).
* In the closed-loop process, each frame goes through the whole chain, then the LED (mean of
  its zone above a threshold measured between trials) replaces the raw zone membership of the
  ticked actions' zones (others: outside) and the decision is forced to "sure". Hysteresis,
  entry delay and modes apply as usual. Only the ticked actions fire. Rules are re-armed before
  each trial: every trial is a first entry (`core/endToEndAnalysis.py` computes the delays).
* Times on the PC are from the LED switching on, dated by the arrival of `!` minus half the
  serial round trip (~1 ms uncertainty). The A0 edge is timed by the Arduino itself (~30 µs).
  With several actions, the hardware edge is the FIRST edge of the trial, whichever action.
* Every wait is bounded; Stop sends `X` to the Arduino (LED off). Recording, areas, rules,
  devices and model are locked during the test.

## Saving test results

"Save test results" (latency test and "Select devices") saves the raw measurements, not only the
statistics, in a folder chosen once for all tests:
* latency test: `latency_test_DD-MM-YYYY_hh-mm-ss/` with `pings.csv`, `trials.csv`,
  `led_samples.csv` (every frame read), `summary.json`, the settings, and with "Save images"
  `images/trial_NNN/` (3 frames: just before the detection, the detection, just after);
* device tests: `<device>_<test>_DD-MM-YYYY_hh-mm-ss.json` (result, raw values, settings);
* end-to-end test: `end_to_end_test_DD-MM-YYYY_hh-mm-ss/` with `results.csv` (one row per trial
  and action, every stage), `cl_frames.csv` (every processed frame), `device_fired.csv`,
  `arduino_trials.csv`, `led_samples.csv`, `pings.csv`, `summary.json`, the settings (rules,
  areas, model, devices, camera) and, in signal mode, `signals/trial_NNN.csv`.

## Process priorities

Set in `config.PROCESS_PRIORITY`: acquisition and closed loop high, GUI below normal, the others
normal. Never REALTIME. Without `psutil`, everything stays at normal priority.

## Session folder

`<name>_session_DD-MM-YYYY_hh-mm-ss/` (never overwritten):

| file | content |
|---|---|
| `video.avi` | raw frames (MJPG by default, see `config.py`) |
| `timestamps.csv` | per frame: video index, acquisition id, frame `perf_counter_ns` (frame available), time from start, wall clock, request and published times |
| `recording_summary.json` | frames written / dropped, real fps, stop reason, clock reference |
| `session.json` | start / end date and time, parameters, summary |
| `metadata.json`, `animal.json`, `areas.json`, `camera_settings.json`, `calibration.json` | the settings |

With a model loaded (closed-loop, or baseline), the recording adds `model.json`, `rules.json`,
`closed_loop.csv` (one row per processed frame: times of each stage, markers, decision, zones, rule
outputs) and `cl_events.csv` (orders sent with their frame id, play / pause). A closed-loop
recording also adds `devices.json` and `device_log.csv` (orders received and executed, device
states). All times are `perf_counter_ns`, like the video timestamps.

Times of each stage in `closed_loop.csv`: `request_ns` (camera process starts waiting for the
frame), `frame_ns` (frame available, after `retrieve()`: the frame time), `published_ns` (frame copied into the ring), `wake_ns` (closed-loop process takes
the frame), `inference_start_ns` (frame copied out of the ring), `pose_ns` (DLC-Live done),
`decision_ns` (decision, zones, rules), `commands_sent_ns` (orders written to the devices process,
empty if none), `loop_end_ns` (pose sent to the GUI).

`camera_settings.json` holds the requested values, the camera readback (`.get()`) and the
measures taken on the images (fps, size, mean level).
