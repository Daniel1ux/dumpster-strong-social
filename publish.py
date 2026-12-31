# Publishes the approved posts of queue.json on @dumpstrong through the official Instagram API. Standard library only.
#   python publish.py check          who the token belongs to, and how many posts are left today
#   python publish.py dry            what would go out now, without posting
#   python publish.py due            posts what is due (approved, time passed, at most 6 hours late, not on the profile yet)
# Login: Unified login (system user token, graph.facebook.com). Meta no longer offers the old Instagram login to new apps.
# Token: environment variable IG_TOKEN, or IG_TOKEN=... in ~/.config/dumpster-strong-ig/.env. It is never printed.
import datetime as dt, json, os, sys, time, urllib.error, urllib.parse, urllib.request
HERE = os.path.dirname(os.path.abspath(__file__))
API = os.environ.get('IG_API', 'https://graph.facebook.com/v27.0')
MEDIA = os.environ.get('IG_MEDIA_BASE', '').rstrip('/')
ENV = os.path.join(os.path.expanduser('~'), '.config', 'dumpster-strong-ig', '.env')
ACCOUNT, LATE_H, WAIT = 'dumpstrong', 6, float(os.environ.get('IG_WAIT', 20))
ACCOUNT_ID = '17841450599447740'   # @dumpstrong, as shown in the Meta app dashboard


def token():
    t = os.environ.get('IG_TOKEN', '').strip()
    if not t and os.path.exists(ENV):
        for l in open(ENV, encoding='utf8'):
            if l.startswith('IG_TOKEN='): t = l[9:].strip()
    if not t: sys.exit('No token yet. Run conectar-instagram.cmd first.')
    return t


def call(method, path, tk, **p):
    data = urllib.parse.urlencode({k: v for k, v in p.items() if v is not None})
    u = f'{API}/{path}' + ('?' + data if method == 'GET' and data else '')
    r = urllib.request.Request(u, data=data.encode() if method == 'POST' else None, method=method, headers={'Authorization': 'Bearer ' + tk})
    try:
        return json.load(urllib.request.urlopen(r, timeout=60))
    except urllib.error.HTTPError as e:
        try: m = json.load(e).get('error', {})
        except Exception: m = {}
        raise RuntimeError(f"{method} {path.split('?')[0]}: HTTP {e.code} {m.get('code', '')} {m.get('message', '')} {m.get('error_user_msg', '')}".replace(tk, '***')) from None


def accounts(tk):
    """{username: id} of the Instagram accounts this token can use. /me is the system user here, not the Instagram account."""
    L = call('GET', 'me/assigned_instagram_accounts', tk, fields='id,username', limit=100).get('data', [])
    if not L: L = [call('GET', ACCOUNT_ID, tk, fields='id,username')]      # Meta can return an empty list: ask for the account itself
    return {a.get('username'): a['id'] for a in L}


def me(tk):
    a = accounts(tk)
    if ACCOUNT not in a: sys.exit(f"This token is for {', '.join('@' + str(u) for u in a)}, not for @{ACCOUNT}. Nothing was posted.")
    return a[ACCOUNT]


def expiry(tk):
    try: e = call('GET', 'debug_token', tk, input_token=tk).get('data', {}).get('expires_at')
    except Exception: e = None
    if e is None: return 'Could not read when the token expires.'
    return 'The token does not expire.' if e == 0 else 'The token expires on ' + dt.datetime.fromtimestamp(e, dt.timezone.utc).strftime('%Y-%m-%d') + '.'


def ready(cid, tk):
    for _ in range(45):
        s = call('GET', cid, tk, fields='status_code,status')
        if s['status_code'] == 'FINISHED': return
        if s['status_code'] in ('ERROR', 'EXPIRED'): raise RuntimeError('Instagram refused the file: ' + str(s.get('status')))
        time.sleep(WAIT)
    raise RuntimeError('Instagram is still processing the file after 15 minutes')


def due(now, posted):
    q = json.load(open(os.path.join(HERE, 'queue.json'), encoding='utf8'))
    out = []
    for p in q:
        late = (now - dt.datetime.fromisoformat(p['when'])).total_seconds() / 3600
        if p['approved'] and p['id'] not in posted and 0 <= late <= LATE_H: out.append(p)
        elif p['approved'] and p['id'] not in posted and late > LATE_H: print('MISSED (more than 6 hours late, not posted):', p['id'])
    return out


def publish(p, uid, tk):
    url = lambda f: f'{MEDIA}/{urllib.parse.quote(f)}'
    if p['kind'] == 'reel':
        c = call('POST', f'{uid}/media', tk, media_type='REELS', video_url=url(p['files'][0]), caption=p['caption'], share_to_feed='true', thumb_offset=p.get('cover_ms'))['id']
    else:
        kids = [call('POST', f'{uid}/media', tk, image_url=url(f), is_carousel_item='true', alt_text=a)['id'] for f, a in zip(p['files'], p['alt'])]
        for k in kids: ready(k, tk)
        c = call('POST', f'{uid}/media', tk, media_type='CAROUSEL', children=','.join(kids), caption=p['caption'])['id']
    ready(c, tk)
    i = call('POST', f'{uid}/media_publish', tk, creation_id=c)['id']
    return i, call('GET', i, tk, fields='permalink').get('permalink')


def main(cmd):
    now = dt.datetime.fromisoformat(os.environ['IG_NOW']) if os.environ.get('IG_NOW') else dt.datetime.now(dt.timezone.utc)
    pf = os.path.join(HERE, 'posted.json'); posted = json.load(open(pf, encoding='utf8')) if os.path.exists(pf) else {}
    if cmd == 'dry':
        L = due(now, posted); [print('WOULD POST', p['id'], p['kind'], p['files']) for p in L]; print(len(L), 'due now'); return
    tk = token()
    uid = me(tk)
    if cmd == 'check':
        l = call('GET', f'{uid}/content_publishing_limit', tk, fields='quota_usage,config').get('data', [{}])[0]
        print(f"Connected to @{ACCOUNT}. Posts used in the last 24 hours: {l.get('quota_usage', 0)} of {l.get('config', {}).get('quota_total', '?')}"); print(expiry(tk)); return
    L = due(now, posted)
    if not L: print('Nothing due.'); return
    if not MEDIA: sys.exit('IG_MEDIA_BASE is not set')
    live = [(m.get('caption') or '').split('\n')[0].strip() for m in call('GET', f'{uid}/media', tk, fields='caption', limit=25).get('data', [])]
    fail = 0
    for p in L:
        if p['caption'].split('\n')[0].strip() in live:            # posted by hand, or a run that stopped after posting
            posted[p['id']] = {'note': 'already on the profile'}; print('Already on the profile:', p['id'])
        else:
            try:
                i, link = publish(p, uid, tk); posted[p['id']] = {'media': i, 'link': link, 'at': now.isoformat(timespec='minutes')}; print('POSTED', p['id'], link)
            except Exception as e:
                fail += 1; print('FAILED', p['id'], str(e).replace(tk, '***'))
        json.dump(posted, open(pf, 'w', encoding='utf8'), indent=1)
    sys.exit(1 if fail else 0)


if __name__ == '__main__':
    c = sys.argv[1] if len(sys.argv) > 1 else 'dry'
    if c not in ('check', 'dry', 'due'): sys.exit('Use: check, dry or due')
    try: main(c)
    except (RuntimeError, urllib.error.URLError) as e: sys.exit('ERROR ' + str(e))
