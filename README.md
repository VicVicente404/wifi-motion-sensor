# Wi-Fi Motion Sensor

**Wi-Fi Motion Sensor** detects movement without cameras or wearables. A body moving between two ESP32 boards (Vespa) disturbs the Wi-Fi signal between them. The system captures that disturbance as **CSI (Channel State Information)** and turns it into a live Doppler spectrogram.

## Features
- Live spectrogram of movement (0 to 30 Hz Doppler)
- Motion detected / still indicator, with calibration (`C`) against an empty room
- Automatic selection of usable subcarriers and rejection of outlier frames
- Demo mode with simulated data, so it runs without hardware
- Optional recording of raw CSI to a file

**Stack:** Arduino/ESP32 firmware (C++), Python (NumPy, SciPy, Matplotlib, PySerial).

## How it works

```
 Transmitter (TX / AP)  ~~~ Wi-Fi, 100 packets/s ~~~>  Receiver (RX)  --USB serial-->  PC (Python)
   power bank                                          captures CSI                    spectrogram
```

1. **The transmitter** creates the `Vespa_CSI_TX` network and sends 100 UDP packets per second.
2. **The receiver** joins that network, captures the CSI of every packet and streams it over serial (1 Mbaud) as
   `CSI,seq,timestamp_us,rssi,dropped,amp0,...,amp63`.
3. **The Python script** cleans the data, resamples it to 100 Hz, removes slow drift and computes the
   spectrogram. A person walking between the boards puts energy into higher Doppler frequencies.

## Project structure

```
python/csi_espectrograma.py        # live viewer
firmware/transmitter/               # access point / transmitter firmware
firmware/receiver/                  # receiver firmware (connected to the PC)
```

## Usage

1. Flash `firmware/transmitter/transmitter.ino` to the transmitter board and power it from a power bank.
2. Flash `firmware/receiver/receiver.ino` to the receiver board and plug it into the PC.
3. Close the Arduino IDE Serial Monitor (only one program can use the port at a time).
4. Install the dependencies and run:

```bash
pip install -r requirements.txt
python python/csi_espectrograma.py --porta COM10            # live
python python/csi_espectrograma.py --demo                   # simulated, no hardware
python python/csi_espectrograma.py --porta COM10 --salvar recording.csv
```

(`--porta` = serial port, `--salvar` = save raw CSI lines to a file.)

**Window keys:** `C` calibrates (with the room empty and still), `R` removes the calibration.

## Notes

- Change the `ssid` / `password` in both `.ino` files before publishing the repository.
- The Wi-Fi channel (6) and the packet rate (100 packets/s) must match across TX, RX and Python (`FS`).

## Publishing to GitHub
```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\publicar.ps1 -Repo https://github.com/YOUR_USER/wifi-motion-sensor.git
```
