# Startup Commands

## Interactive Keyboard Control

Start the UDP VRX client in interactive keyboard mode. The program listens for
keyboard input, sends the corresponding simulated VRX key commands, and monitors
UDP responses. Press `Q` to exit.

```powershell
python udp_vrx_client.py keyboard
```

## Wireless Status Query

Send a wireless-status request to the default VRX endpoint
(`192.168.1.100:9001`) and then continuously listen for UDP responses. Press
`Ctrl+C` to stop.

```powershell
python udp_vrx_client.py status
```

## Dual Ctrl and OSD UDP Diagnostics

Start Ctrl UDP 9001 and OSD UDP 9200, send the OSD mode-switch packet on the
Ctrl channel, wait 500 ms, send probe bytes `11 12 13 14` on the OSD channel,
and print Ctrl responses plus reassembled MSP v1/v2 traffic. Press `Ctrl+C` to
close both sockets.

```powershell
python udp_vrx_client.py osd
```

Use the USB-C device profile:

```powershell
python udp_vrx_client.py --profile usb-c osd
```

Override endpoints explicitly:

```powershell
python udp_vrx_client.py --host 192.168.1.100 --ctrl-port 9001 --osd-port 9200 osd
```

Probe and listen without sending the OSD mode-switch packet:

```powershell
python udp_vrx_client.py osd --no-mode-switch
```

## Passthrough Mode Switch

Send only a mode-switch packet through Ctrl UDP 9001, then listen for Ctrl
responses:

```powershell
python udp_vrx_client.py set-mode osd
python udp_vrx_client.py set-mode crsf
```
