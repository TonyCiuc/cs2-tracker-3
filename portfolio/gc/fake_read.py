#!/usr/bin/env python3
"""portfolio/gc/fake_read.py -- the stand-in for read_storage.js in tests and
offline demos (steam/storage_read.py runs it when TRACK2P_FAKE_GC names a
fixture).

It takes its input the way the Node helper does (one JSON line on stdin) and
replays the fixture's JSON lines on stdout. It also checks the one promise the
helper makes about the sign-in token: it arrives on stdin and nowhere else.
If the token turns up in argv or the environment, it says so and stops.

A fixture line {"type": "sleep", "s": 0.2} pauses; {"type": "expect_mode",
"mode": "inspect"} stops with an error unless the input asked for that mode;
{"type": "stderr", "bytes": 200000} writes that much to stderr (more than a
pipe holds: the reader must drain it while it reads stdout).

    python3 -I fake_read.py <fixture.jsonl>
"""
import json
import os
import sys
import time


def main():
    if len(sys.argv) != 2:
        print(json.dumps({'type': 'error', 'code': 'bad_input', 'message': 'usage: fake_read.py <fixture>'}))
        return 2
    try:
        inp = json.loads(sys.stdin.readline() or '{}')
    except ValueError:
        inp = {}
    token = str(inp.get('refresh_token') or '')
    if not token or not str(inp.get('steamid') or '').isdigit():
        print(json.dumps({'type': 'error', 'code': 'bad_input', 'message': 'a refresh token and a steamid are needed'}))
        return 1
    if any(token in a for a in sys.argv) or any(token in v for v in os.environ.values()):
        print(json.dumps({'type': 'error', 'code': 'leak', 'message': 'the token was passed outside stdin'}))
        return 1
    with open(sys.argv[1], encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            if obj.get('type') == 'sleep':
                time.sleep(float(obj.get('s') or 0))
                continue
            if obj.get('type') == 'stderr':
                sys.stderr.write('x' * int(obj.get('bytes') or 0) + '\n')
                sys.stderr.flush()
                continue
            if obj.get('type') == 'expect_mode':
                if inp.get('mode') != obj.get('mode'):
                    print(json.dumps({'type': 'error', 'code': 'bad_input', 'message': 'unexpected mode'}))
                    return 1
                continue
            if obj.get('type') == 'account' and obj.get('steamid') == '{steamid}':
                obj['steamid'] = inp['steamid']
            sys.stdout.write(json.dumps(obj) + '\n')
            sys.stdout.flush()
    return 0


if __name__ == '__main__':
    sys.exit(main())
