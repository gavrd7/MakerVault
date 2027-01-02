# Try the Weigh Station without hardware

This standard-library Python client exercises the same endpoints and permissions as a physical station. It does not install anything on the server, bypass authentication, or simulate a printer. Run it from a development checkout against a test account and a disposable test spool: explicitly confirming a reading **does update that spool's inventory**.

Use your MakerVault HTTPS origin, with a certificate trusted by the Python runtime. The simulator does not disable certificate checks or follow redirects. Local developers can use `--allow-local-http` for loopback with Django DEBUG intentionally enabled. Do not use DEBUG or plain HTTP on staging or production.

## Simulate an RFID scan and weighing

1. In the test account, create a spool and link a test RFID or NFC UID with the existing Maker Tags interface.
2. Run the simulator. Use the UID you linked; the example below represents a gross reading of 784 g with a verified 224 g empty spool.

   ```bash
   python scripts/simulate_weigh_station.py https://maker.example.org \
     standalone --tag A1B2C3D4 --weight 784.00 --tare 224.00
   ```

3. Approve the displayed pairing code in **Settings → Connected Devices** as a Weigh Station, granting weight measurement and device status permissions. The simulator announces its device ID but never prints the issued credential.
4. Check the preview. Type `yes` to commit the reading and verify 560 g in the spool history, or press Enter to cancel and confirm the inventory is unchanged.

You can omit `--tare` when MakerVault reports a known empty-spool weight. Use `--session-tared` only when the submitted reading already represents filament only after a verified empty-spool tare. An unknown UID reports a lookup result without creating a tag or updating a spool.

## Send a request from MakerVault

Open a listener before initiating a request:

```bash
python scripts/simulate_weigh_station.py https://maker.example.org \
  listen --weight 784.00 --tare 224.00
```

Approve pairing as above. In MakerVault select **Weigh spool** on a disposable spool (it can be untagged), select the simulator, and send the request. The simulator accepts it, supplies its reading, and waits for the browser to confirm or cancel. To exercise cancellation at the station, replace the reading arguments with `--cancel`. Requests that expire while the simulator is offline remain subject to server-side expiry.

## Clean up and troubleshoot

- The simulator's pairing credential is held in memory for that run. Revoke or remove temporary devices in Connected Devices when finished. If the one-time pairing response was lost, check for the device entry before trying again.
- For repeated tests with an existing, authorised **paired station** credential, you may supply it through the private environment variable `MAKERVAULT_WEIGH_TOKEN`. Do not put it in command arguments, shell history, or shared logs.
- On a lost confirmation response, the simulator checks the outcome by the original request UUID before retrying the same preview. If it still cannot recover, check the spool history before trying again. With the same credential, `status <request-uuid>` queries the recorded outcome.
- The simulator does not validate load-cell stability, calibration, electronics, or RFID hardware. See the [firmware API contract](WEIGH_STATION_API.md) for protocol details.
