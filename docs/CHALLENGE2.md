# Challenge 2 — quick start
## 1. On your Mac
Unzip the patch in the root of the existing ChallengesRobo folder. It does not contain or replace challenges/balance.py, tests/test_balance.py, vendor files, or the existing virtual environment. Run:
```bash
cd ~/Downloads/ChallengesRobo
.venv/bin/python -m challenges.voice_gesture mock
.venv/bin/python -m pytest -q tests/test_voice_gesture.py
```
The mock prints four simulated gesture events. It is NOT a live voice or hardware test.

## 2. On Robert (Thor)
Connect to the approved network. Ask for the exact Thor IP and SSH user, confirm that it is the ADU, firmware version, and that the team permits installation, audio use and upper-body motion playback. Run the read-only preflight (copy the script to the remote user directory, not system directories). No secret sharing.
```bash
ssh USER@ROBOT_IP
hostname
uname -m
cat /etc/nv_tegra_release
free -h; df -h /
nvidia-smi
python3 -c 'import torch; print(torch.__version__, torch.cuda.is_available(), torch.version.cuda)'
ls ~/.cache/huggingface/hub
```
Use existing PersonaPlex if present. Otherwise, with approval, clone NVIDIA/personaplex, use a compatible existing GPU environment, install its moshi package and Opus prerequisite if necessary, accept the model license, and authenticate privately. Do not replace system CUDA, JetPack or PyTorch.
```bash
git clone https://github.com/NVIDIA/personaplex.git
cd personaplex
python3 -m venv --system-site-packages .venv
source .venv/bin/activate
python -m pip install ./moshi
python -m moshi.server --help
```
Check launch options for the checked-out version. Launch on the approved local-only transport with the event team. Default port 8998. Use HTTPS/WSS or a loopback-only connection through authenticated SSH tunnel; never expose an unauthenticated model server to an untrusted network. If official server cannot bind exclusively to loopback, use the team's approved isolated network/firewall configuration, not a global firewall change.
Main weights are ~16.7 GB, so cache and GPU compatibility are critical. The official Web UI is the first live speech test.

## 3. Fast external audio fallback (Robert performs inference)
If the team approves a laptop headset or a USB audio device, use this client. On Mac, create a separate voice environment; do not change the balance project venv.
```bash
cd ~/Downloads/ChallengesRobo
python3 -m venv .voice-venv
source .voice-venv/bin/activate
python -m pip install -r requirements-voice.txt
python -m sounddevice
```
If torch/Opus installation fails, use the NVIDIA UI first, and consult the exact PersonaPlex version's sphn dependency. PortAudio must be present; install only on a machine you are authorized to administer.
From a separate Mac terminal, assuming approved server listens with plain WS on loopback and port 8998:
```bash
ssh -N -L 8998:127.0.0.1:8998 USER@ROBOT_IP
```
Client:
```bash
python -m challenges.voice_gesture live --server ws://127.0.0.1:8998
```
Use --input-device and --output-device with integers from python -m sounddevice when the defaults are wrong. For a secure endpoint use wss:// and --cafile with the trusted certificate; never disable TLS verification. Use a headset or validated echo cancellation to prevent feedback and false voice activity. This uses external audio endpoints, not the robot's stock speaker unless they are mapped to a verified approved local PortAudio device. It does not fulfill stock-speaker acceptance by itself. Voice client/codec have not been exercised in the provided environment.

## 4. Robot audio and gestures (only after authorization)
Check the actual firmware against the official documents, use the team's SDK example and verify interface types/read-only status:
- v3.2 interactive guide documents microphone protobuf topic `/agent/process_audio_output/pb_3Aaimdk_2Eprotocol_2EProcessedAudioOutput`, ProcessedAudioOutput, 16 kHz mono S16LE. Robot speaker streaming uses `/audiohal/audio/playback`, AudioPlayback, with audio focus acquisition.
- The stock ROS2 microphone/speaker bridge is not implemented in this patch. Do not claim it works. Team-provided audio routing or approved external devices are the immediate fallback. Use 24 kHz PersonaPlex audio and conversion as necessary.
- AimDK v3.2 motion playback RPC is implemented in adapter.py. Fill config with the verified exact RPC URL and approved MCAP resources. The config must explicitly say approved=true and match firmware 3.2.x; other versions must be verified before use.
- An event-team-verified asynchronous local status function must return "ready" only with fresh confirmed safe, owned, neutral state; "busy" only for the currently accepted action; otherwise "unsafe". Use a real SDK status/ownership check, never a constant or timer. The adapter waits for busy followed by ready, and disarms on any uncertain outcome.
- Hardware mode remains disabled unless both explicit flags and the actual status provider are supplied. Cancelling a local request cannot retract an accepted action; hardware cancellation disarms and asks the operator to use the approved stop/recovery procedure. No automatic reset/torque or balancing commands.
- Only after supervised verification run live with --enable-motion --motion-config PATH --status-provider MODULE:ASYNC_FUNCTION. Do not run this until the team authorizes it. The status provider is intentionally not supplied because the robot's actual status API is not confirmed.
- See sample motion_config.example.json. It cannot actuate as supplied.

## Measurements and limitations
Report: artifacts/challenge2_report.json. Software VAD is a threshold baseline, not robust echo-aware turn detection. Playback timing is estimated at the audio write call; dispatch offset is not measured physical gesture onset. No guarantee of phrase-level synchronization, dynamic hand trajectory generation, or real-time hardware safety. All test results are local mock tests. Test with the operator and stop on uncertainty.
No firmware changes, balance changes or physical movement were performed by this implementation.

## Sources
- https://github.com/NVIDIA/personaplex
- https://github.com/NVIDIA/personaplex/blob/main/moshi/moshi/server.py
- https://huggingface.co/nvidia/personaplex-7b-v1
- https://open.agibot.com/docs/en/aimdk/a3-ultra/v3_2/dev_guide/08-interactive_guide
- https://open.agibot.com/docs/en/aimdk/a3-ultra/v3_2/dev_guide/07-10-skill_poilt
