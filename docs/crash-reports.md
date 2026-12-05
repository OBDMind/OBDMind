# Crash reports

When OBDMind itself fails (a bug in OBDMind, not an error answer from the vehicle or the
adapter), it stops with this message and saves one small zip file:

```
OBDMind stopped: something went wrong inside OBDMind. This is a bug in OBDMind,
not a problem with your vehicle or adapter.

A crash report was saved as one file:
  C:\...\OBDMind\crash-reports\obdmind-crash-20261205-085444.zip

To get it fixed, email that file to endurodave.dev@gmail.com, with a line about what you were
doing. Nothing has been sent: you decide.
```

On Windows, File Explorer opens with the file selected, ready to drag into an email. In the
menu, OBDMind goes back to the menu afterwards.

**Nothing is sent automatically.** The file stays on your computer until you email it.

## What is in the zip

| File | What |
|---|---|
| `README.txt` | what the zip is, where to send it, and this list |
| `crash.txt` | the error and where in OBDMind it happened; OBDMind, Python and operating system versions; the command you ran |
| `adapter.txt` | the adapter's identity as it reports it (e.g. "OBDLink MX BT r2.2", firmware "STN1151 v4.0.2", "ELM327 v1.3a"), the connection (Bluetooth, USB, ENET, simulator), its port and paired Bluetooth name, the vehicle bus found |
| `traffic.txt` | the last 400 messages between OBDMind and the adapter: the vehicle's answers, such as module part numbers, trouble codes and readings |

What it does **not** hold:

- your full VIN: every VIN is cut to its first 11 characters (make, model, year, plant), and the
  answers to VIN reads are removed from the traffic;
- your name: the home folder path (`C:\Users\<name>`) is replaced by `~`;
- any other file from your computer: no captures, reports, recordings or audit log.

Open the zip to check; it is plain text.

## Where it goes

`crash-reports/` next to `reports/`: in the OBDMind folder when running from it, otherwise
`~/.obdmind/crash-reports/`. `OBDMIND_CRASH` chooses another folder; `OBDMIND_NO_EXPLORER=1`
stops File Explorer from opening.

## For developers

`src/obdmind/crash.py`. The traffic is kept in memory only (`crash.TRAFFIC`):

- `ElmLink.command()` keeps every raw command and answer (AT and ST commands included).
- `GuardedLink` keeps request and answer bytes for links that keep no raw traffic of their own
  (ENET, simulator).
- A request is a VIN read when it starts with `09 02`, `22 F1 90` or `1A 90`; its answer is
  never stored.

`cli.main()` and the menu treat the errors OBDMind expects (`ObdMindError`, missing files, bad
input) as messages; any other exception is a bug and gets a crash report (exit code 2). The
MCP server does not write them: an exception in a tool goes back to the agent as an error.
