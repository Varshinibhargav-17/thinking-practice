# Thinking practice

A small, non-clinical decision-making exercise for a coach and learner who do not communicate directly. Codex assisted in generating this prototype and its tests.

## Run on one computer

Requires Python 3 (tested with Python 3.14), with no third-party packages. In PowerShell, from this folder:

```powershell
python app.py
```

1. Open http://127.0.0.1:8000 in your first browser window. Load the fictional example, or enter another fictional, non-sensitive scenario; select principles and create the exercise.
2. This is the coach window. Save the coach link privately, then copy the learner link shown on the coach page. Open a second browser window (or a private window), paste the learner link into its address bar, and open it. You can play both roles yourself; keep the server running in the PowerShell window.
3. In the learner window, write and save an initial response, consider the reflection prompts, and submit a revised response. The initial response locks when saved; both responses go to the coach when the revision is submitted.
4. Return to the coach window and refresh. Compare the responses and save an assessment for each selected principle. Reload either window to check the saved data.
5. Stop the server with Ctrl+C. Start it again from the same directory and revisit the saved links to check persistence.

The database is `thinking.db` in the working directory and is excluded from the submission by `.gitignore`. The ignore file allows only the five reviewed project files; explicitly review any new files before changing that list. The database may contain exercise content and access links, so do not share it. Never put personal or sensitive data in the prototype. Set `THINKING_DB` to another path if needed; `PORT` changes the default port 8000. The default bind address is `127.0.0.1`, accessible only from the host computer.

## Optional demonstration on two devices

Use this only on a trusted private network with fictional, non-sensitive data. The server listens on the chosen private network interface; anyone able to reach it can open the creation page, and anyone who obtains a role link can use it. Traffic is unencrypted and may be visible or changed on the network. Private addressing does not guarantee isolation from the public internet: do not configure port forwarding, tunnels, a public proxy, or other public exposure. Stop the server after the demonstration. This is not a production deployment.

1. Connect both devices to the same trusted private network. On the host, run `ipconfig` and find the **IPv4 Address** for the active Wi-Fi or Ethernet adapter, for example `192.168.1.42`. Use the host's actual address, not this example. The address must be a specific RFC 1918 address in `10.x.x.x`, `172.16.x.x`–`172.31.x.x`, or `192.168.x.x`; wildcard and public bind addresses are rejected.
2. In a PowerShell window on the host, replace the example with that address and start the server:

   ```powershell
   $env:BIND_ADDRESS = '192.168.1.42'
   python app.py
   ```

3. On the host, open `http://192.168.1.42:8000` using the same actual address. Create an exercise, save the coach link and copy the learner link. Because the page was opened using the host address, its displayed learner link uses that address too. If you have a link that says `localhost` or `127.0.0.1`, replace **only** that host portion with the host's private IPv4 address, retaining the port and full `/learner/...` token; `localhost` on the learner device means the learner device itself.
4. Give only the learner link to the second device. Open it there and complete the response and revision. On the host, refresh the coach link and assess the responses. Reload on both devices, and optionally stop and restart the server with the same address and working directory to check persistence.
5. Stop the server with Ctrl+C. To return to the default in the same PowerShell window, run `Remove-Item Env:BIND_ADDRESS` before starting it again.

The operating system firewall may block connections, and guest Wi-Fi or client isolation may prevent devices from communicating. Use an appropriately scoped existing private-network firewall rule if available; do not disable the firewall or expose the port publicly. If the host's address changes, use the new address to start the server and replace the host portion of the saved links; the token remains the same. The two-device flow has not been verified in this environment.

## Tests

```powershell
python -m unittest -v
```

Tests use temporary databases. They exercise creation and form validation, link extraction, role separation, selected prompts, two completed exercises, unauthorized assessment attempts, bind-address validation, and persistence through actual server process restarts. Browser appearance, assistive technology and two-device network access still require manual testing.

## Flow and decisions

The coach chooses a scenario and one or more principles. Each principle maps to a fixed, labeled reflection prompt; there is no model or paid API. The learner's initial response is locked when saved, and the revised response is locked when submitted to the coach. Both roles can see the completed comparison. The coach privately rates both versions against the selected principles, aided by brief cues about observable text. Ratings are the coach's judgment about this exercise, not objective scores or proof of durable improvement. There are no messages or free-text coach feedback.

Python's standard-library HTTP server and SQLite keep setup simple. Each exercise has two independently generated random bearer tokens. Server-side routes check the role for the supplied token; learner pages do not include coach links or assessments. Validation errors retain ordinary form inputs and selected assessments; unexpected network failures or stale submissions may still require copying text before retrying.

## Limits and assumptions

This is a local work-sample prototype, not production security. Anyone with a link has that role's access; links can leak through browser history, screenshots, logs, or sharing. The server's request log includes link tokens. There are no accounts, expiration, revocation, rate limiting, CSRF protection, encryption at rest, or HTTPS. Do not use real personal or sensitive information. One learner submission per exercise is assumed; a new learner needs a new exercise. The coach retains access to the learner link. The application does not automatically measure improvement or verify that the same person completed both responses.

With more time: add authenticated access and link revocation, HTTPS and CSRF defenses, safer deployment practices, accessibility and usability testing with participants, and a study using repeated tasks and independent ratings to investigate whether learning transfers over time.
