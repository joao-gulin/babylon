# Let an AI assistant use Babylon

Babylon can be an MCP server: Claude, or another assistant that speaks the Model Context Protocol, can then look at your TV station and use it. For example:

- "I just installed Babylon. What do I do next?"
- "Why is that film not here yet?"
- "Make a channel with 90s action films on number 12."
- "What is on tonight, and is anything broken?"
- "Rebuild the cartoon channel every Sunday morning."

## Connect it
[Build the app](../README.md) first. For Claude Code, once, from the project folder:

    claude mcp add --scope user babylon -- "$PWD/app/src-tauri/target/release/babylon" --mcp

Other assistants: the command is `babylon` with the argument `--mcp`, over standard input and output. The app does not have to be open, and nothing is opened to the network. After you build a new version, a running server goes over to it by itself within a few seconds, when no task is running and the new one answers. An assistant that does not notice new tools has to start its session again.

It uses the project folder you chose in the app. `BABYLON_HOME` chooses another.

## What it can do

| Area | Tools |
|---|---|
| Start | `setup_progress`: which steps of the setup are done, what comes next and how. It works before anything is installed |
| Look | `status`, `logs`, `timers`, `whats_on`, `see_channel`, `downloads` |
| Library | `my_library`, `title_files`, `subtitles`, `discover`, `title_details`, `request_title`, `title_progress`, `search_again` |
| Channels | `channels`, `channel_options`, `check_channels`, `needs_attention`, `holidays`, `change_holiday`, `try_channel`, `save_channel`, `stop_channel` |
| Automations | `automations`, `save_automation`, `switch_automation` |
| Tasks | `tasks`, `run_task`, `task_output`, `stop_task`, `service_action` |

Changing channels goes in four steps: `try_channel` shows what new settings would do and saves nothing, `save_channel` saves them, `run_task` puts them on air (also for a list of channels at once), and `check_channels` looks for faults.

Answers are kept short, because an assistant pays for every word. `needs_attention` takes a `kind` and `tasks` a `group` to give only that part. `needs_attention` counts every kind first, and puts items with the same repair in one group: what stands above them is true of all of them. `tasks` leaves out fields that are empty.

`status` also answers when Docker is missing or not running: `docker` then says what is wrong, and the data of the computer is still there. `logs` gives the same explanation as an error.

When something looks wrong on a channel, `see_channel` plays it for some seconds and gives the assistant six pictures of it. `title_files` says which sound and subtitles a file has and which of them the channel picks.

## What keeps it safe
- **Setup tasks, removing channels and deleting automations** are not possible here. Use the app.
- What interrupts viewers or replaces a schedule first gives back a question, and works only when called again as confirmed. This helps a careful assistant, but it is the assistant that confirms. **Keep your assistant's own question before it runs a tool turned on** for the tools that change something.
- Your passwords and keys are replaced by `[hidden]` in every answer, also in logs. Titles, log lines, pictures from `see_channel` and your settings do go to the assistant, and so to the company that runs it.
- Buttons in `catalog.local.json` can be run too, except those in the group *Setup*.
- A task the assistant started ends when its session ends.
