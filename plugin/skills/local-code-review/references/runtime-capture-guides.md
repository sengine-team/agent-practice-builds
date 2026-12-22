# Capture and review each runtime surface

Prove the user's goal end to end before judging the interface. Use one bundle per journey
and surface. For a handoff, capture the sending action and the receiving result. Name both
bundles in each journey record.

## Record the journey and capture health

Copy this outline to `journey.txt`. Use exact keys, requests, or commands so another reviewer
can follow the same path.

```text
Feature, surface, and user goal:
Target Git SHA, build identity, and launch command:
Environment, window or terminal size, and fixture:
Starting state:
Actions and relevant error or recovery steps:
Expected final result:
Observed final result and proof files:
Adjacent or sibling reference:
Related journey bundles:
```

Save the concrete result in `outcome.txt`. Include the persisted value, file contents,
reopened state, or a description and filename for a capture that shows the result.
Save the process or service diagnostics in `runtime.log`, including exit or close status.
Keep additional captures with the bundle and cite them in the journey record.

Write `health.json` from the capture driver's observations after recording the final result
and closing the session. The example shows a clean CLI run. For other surfaces, use the
corresponding surface name. For web, also include the integer counts `console_errors` and
`network_errors`.

```json
{
  "revision": "<full target SHA from scope>",
  "surface": "cli",
  "uncaught_errors": 0,
  "crashes": 0,
  "unexpected_exits": 0
}
```

Count exceptions, crashes, and exits using the driver's error events, process status, and
diagnostic logs. Count unexpected signals, timeouts, and events that end the session early.
Keep an expected nonzero exit or rejected request in the transcript with its expected and
actual status. Count it as a failure if it differs from the scenario. Count every uncaught
exception and crash. For an empty diagnostic stream, write the source, capture interval,
and observed zero-event count to the log.
If the driver cannot observe a required signal, record the journey as `Unrun`.

## Desktop GUI with gui-sandbox

1. Use the project's launcher with a private home and fixture. On Omarchy, start a named
   `gui-sandbox` session and launch the installed artifact with `gui-sandbox launch`.
   Confirm the expected window is visible before taking the first capture.
2. Save `start.png` from the entry screen. Drive the changed action with the project's
   controls and use `gui-sandbox key` for keystrokes. Save `result.png` after checking the
   durable outcome, such as reopening a changed preference.
3. Save `adjacent.png` from the screen the user comes from, goes to, or uses for a similar
   task. Capture changed dialogs, recovery states, and a smaller supported window when
   they affect the journey. The capture command inside the sandbox has this form.

   ```sh
   gui-sandbox exec "$sandbox_id" -- grim "$bundle/result.png"
   ```

4. Copy the process and sandbox diagnostics to `runtime.log` before running
   `gui-sandbox down "$sandbox_id"`.
5. Review whether the result persists. Use the screenshots to compare focus and control
   placement, labels, spacing, contrast, and clipping with the adjacent screen. Check that
   a keyboard user can enter and leave dialogs and find the outcome.

## Web with a headless browser

1. Start the target build and disposable services. Use the project's headless browser
   driver with a fresh context and representative viewport. Subscribe to page exceptions,
   browser crashes, console errors, failed requests, and HTTP responses before navigation.
2. Open the real route a user starts from and save `start.png`. Drive the journey to its
   final state, check the visible or persisted result, and save `result.png`. Reload
   when persistence matters. Capture changed loading, empty, validation, and recovery
   states and use a narrow supported viewport when layout matters.
3. Write `console.log` with console levels and messages. Write `network.log` with request
   methods, paths, response status, and request failure reasons. Capture failed requests
   and HTTP errors in the raw log. Mark deliberately rejected requests and their associated
   console messages with the expected scenario. Count unexpected console errors,
   HTTP 4xx/5xx responses, and failed requests in the corresponding health fields.
   Save browser and server diagnostics in `runtime.log`.
4. Review whether the browser reaches the intended result. Inspect heading hierarchy,
   label and error clarity, focus after navigation and validation, and layout at the tested
   sizes. Compare the same controls or feedback in a nearby route when relevant.

## TUI in a pseudo-terminal

1. Run the target in a real pseudo-terminal (PTY) using the project's terminal driver.
   Record the terminal type, row and column count, starting state, and launch command.
   Attach the driver before the first draw.
2. Save the rendered cell grid or a rendered screen dump to `start.txt`. Send the normal
   key sequence and record every key and resize in `keys.txt`, paired with the action or
   state it produced. Save the final rendered grid as `result.txt`. Include a terminal
   image when color, styling, or alignment affects the judgment.
3. Exercise relevant narrow dimensions, selection, scrolling, cancel, and help. Save
   diagnostics and the process exit status in `runtime.log`. Check the persisted
   effect or the destination reached by the final key.
4. Review the end result first. Check that displayed bindings match the keys, focus
   stays visible, help stays reachable, and key hints and data fit on screen.

## CLI and MCP through their real entry points

1. For a CLI, use the shipped entry point and a scratch working directory. Save each
   command with its arguments, working directory, stdout, stderr, and exit status in
   `commands.txt`. Save root and changed-subcommand `--help` output in `help.txt`.
2. For MCP, use a real client over the project's normal transport against the built
   server. Save paired JSON Lines messages in `requests.jsonl` and `responses.jsonl`
   with their IDs. Capture tool discovery, including argument descriptions, in
   `discovery.txt`. Follow the call to its visible or persisted effect in the consumer.
3. Save an invalid input and its recovery in `error.txt`, with expected and actual exit
   status, protocol error, or tool-level error as applicable. Save an equivalent invocation
   or help listing from a sibling subcommand or tool in `sibling.txt`. When no sibling
   exists, record the discovery or root help that shows that and use the root conventions.
4. Review whether the command or call achieved the goal and reported failure correctly.
   Check whether help and errors name the input, explain the problem, and show the next
   action. Compare option names, defaults, argument order, output fields, exit behavior,
   and terminology where the sibling offers the same operation.

## Skills, hooks, APIs, and other surfaces

Use the `other` verification profile and name the actual surface in `journey.txt`.
For a skill, run a real host session and save the prompt, actions, and result. For a
hook, trigger it through the normal host event and save the action or response it causes.
For an API or service, save the real request, response, and observed downstream effect.
Put the exchange in `interaction.txt` and keep the common outcome and diagnostics files.
Review whether the host or consumer received the right result. Check that messages or
errors make sense to the person taking the next step.
