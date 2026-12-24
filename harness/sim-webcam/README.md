# Simulated webcam (dev cluster)

MJPEG cameras for the dev Home Assistant: `kubectl apply -k harness/sim-webcam` (namespace `home-assistant`); `server.py` serves a drawn panorama panned left and right at `http://sim-webcam.home-assistant.svc:8080/stream` (`/snapshot` for a still) and Big Buck Bunny at `/bunny/stream` (`/bunny/snapshot`), 640x360 at 10 fps.
In HA, add each with the MJPEG IP Camera integration ("Simulated webcam", "Simulated webcam (Big Buck Bunny)"). Idle costs no CPU; streaming both costs about 55 millicores.
The init container fetches the clip from download.blender.org once and pre-transcodes a 90 s excerpt into JPEG frames on the `sim-webcam-frames` PVC (about 22 MB); the video and frames are never committed.
Big Buck Bunny © Blender Foundation, CC BY 3.0, peach.blender.org.
