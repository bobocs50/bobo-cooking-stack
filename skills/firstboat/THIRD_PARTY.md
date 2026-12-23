# Third-party notices

Parts of firstboat are ported from [firstmate](https://github.com/kunchenguid/firstmate) by Kun Chen, which is MIT licensed.

| Ported file | From firstmate |
|---|---|
| `scripts/fb_wake.py` | `bin/fm-wake-lib.sh` (the queue), `bin/fm-wake-drain.sh`, `docs/watcher-continuity.md` "Per-actor acknowledgement" |
| `scripts/fb_inbox.py` | `bin/fm-inbox.sh` (note, status, reply, receipts, `--request-id`) |

The ports are rewrites in Python for firstboat's own files and state; they keep firstmate's rules (a row is consumed only by an acknowledgement for its number, given after it was handled; one durable reply per note; a repeated request id is the same note).

```
MIT License

Copyright (c) 2026 Kun Chen

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
