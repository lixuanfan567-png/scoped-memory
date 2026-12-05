"""RB-AUDIT/1 reference control plane; no execution or OS isolation.

Only a trusted host may open the database or supply actor identity. A successful
admission is an audit decision, not an execution receipt or transferable token.
"""
import hashlib
import json
import re
import sqlite3
import time
from contextlib import contextmanager


_ID = re.compile(r'[A-Za-z0-9_.:-]{1,128}\Z')
ZERO = '0' * 64


def ident(value):
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError('invalid identifier')
    return value


def canon(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True)


def digest(value):
    return hashlib.sha256(canon(value).encode('ascii')).hexdigest()


class AuditGateway:
    def __init__(self, path, instance, controller):
        self.path, self.instance, self.controller = path, ident(instance), ident(controller)
        with self.tx() as db:
            db.execute('CREATE TABLE IF NOT EXISTS root (id INTEGER PRIMARY KEY CHECK(id=1), instance TEXT, controller TEXT, goal INTEGER)')
            db.execute('CREATE TABLE IF NOT EXISTS tasks (id TEXT PRIMARY KEY, worker TEXT, goal INTEGER, contract INTEGER, scopes TEXT, expiry INTEGER, budget INTEGER, used INTEGER, revoked INTEGER)')
            db.execute('CREATE TABLE IF NOT EXISTS events (seq INTEGER PRIMARY KEY, prev TEXT NOT NULL, body TEXT NOT NULL, hash TEXT NOT NULL)')
            db.execute('INSERT OR IGNORE INTO root VALUES(1,?,?,1)', (self.instance, self.controller))
            if db.execute('SELECT instance,controller FROM root').fetchone() != (self.instance, self.controller):
                raise ValueError('database ownership mismatch')

    @contextmanager
    def tx(self):
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        try:
            db.execute('BEGIN IMMEDIATE')
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def _event(self, db, actor, task, kind, verdict, reason, details):
        tip = db.execute('SELECT seq,hash FROM events ORDER BY seq DESC LIMIT 1').fetchone()
        seq, prev = (1, ZERO) if tip is None else (tip[0] + 1, tip[1])
        body = dict(instance=self.instance, seq=seq, prev=prev, actor=actor,
                    task=task, kind=kind, verdict=verdict, reason=reason, details=details)
        h = digest(body)
        db.execute('INSERT INTO events VALUES(?,?,?,?)', (seq, prev, canon(body), h))
        return dict(allowed=verdict == 'ALLOW', reason=reason, seq=seq, hash=h)

    def dispatch(self, actor, task, worker, scopes, *, ttl, budget):
        actor, task, worker = map(ident, (actor, task, worker))
        if not isinstance(scopes, (list, tuple)) or not 1 <= len(scopes) <= 64:
            raise ValueError('invalid scope list')
        scopes = sorted(set(map(ident, scopes)))
        if type(ttl) is not int or not 1 <= ttl <= 86400 or type(budget) is not int or not 1 <= budget <= 100000:
            raise ValueError('invalid limits')
        with self.tx() as db:
            goal = db.execute('SELECT goal FROM root').fetchone()[0]
            reason = 'ok'
            if actor != self.controller or worker == self.controller:
                reason = 'identity'
            elif db.execute('SELECT 1 FROM tasks WHERE id=?', (task,)).fetchone():
                reason = 'duplicate_task'
            expiry = int(time.time()) + ttl
            if reason == 'ok':
                db.execute('INSERT INTO tasks VALUES(?,?,?,?,?,?,?,?,?)',
                           (task, worker, goal, 1, canon(scopes), expiry, budget, 0, 0))
            return self._event(db, actor, task, 'dispatch', 'ALLOW' if reason == 'ok' else 'DENY', reason,
                               dict(worker=worker, goal=goal, contract=1, scopes=scopes, expiry=expiry, budget=budget))

    def admit(self, actor, task, operation, *, goal, contract):
        actor, task, operation = map(ident, (actor, task, operation))
        if type(goal) is not int or type(contract) is not int:
            raise ValueError('invalid revision')
        with self.tx() as db:
            current = db.execute('SELECT goal FROM root').fetchone()[0]
            row = db.execute('SELECT worker,goal,contract,scopes,expiry,budget,used,revoked FROM tasks WHERE id=?', (task,)).fetchone()
            if row is None or actor != row[0]: reason = 'identity'
            elif row[7]: reason = 'revoked'
            elif int(time.time()) >= row[4]: reason = 'expired'
            elif goal != current or goal != row[1] or contract != row[2]: reason = 'stale'
            elif operation not in json.loads(row[3]): reason = 'scope'
            elif row[6] >= row[5]: reason = 'budget'
            else:
                reason = 'ok'
                db.execute('UPDATE tasks SET used=used+1 WHERE id=?', (task,))
            return self._event(db, actor, task, 'admit', 'ALLOW' if reason == 'ok' else 'DENY', reason,
                               dict(operation=operation, goal=goal, contract=contract))

    def revoke(self, actor, task):
        actor, task = map(ident, (actor, task))
        with self.tx() as db:
            reason = 'identity' if actor != self.controller else 'ok'
            if reason == 'ok' and not db.execute('UPDATE tasks SET revoked=1 WHERE id=?', (task,)).rowcount:
                reason = 'unknown_task'
            return self._event(db, actor, task, 'revoke', 'ALLOW' if reason == 'ok' else 'DENY', reason, {})

    def advance_goal(self, actor, *, expected_goal):
        actor = ident(actor)
        if type(expected_goal) is not int: raise ValueError('invalid revision')
        with self.tx() as db:
            current = db.execute('SELECT goal FROM root').fetchone()[0]
            reason = 'identity' if actor != self.controller else 'stale' if current != expected_goal else 'ok'
            if reason == 'ok': db.execute('UPDATE root SET goal=goal+1')
            return self._event(db, actor, 'root', 'advance_goal', 'ALLOW' if reason == 'ok' else 'DENY', reason,
                               dict(expected=expected_goal, previous=current))

    def verify(self, checkpoint=None):
        """Verify history and optional independently retained (seq, hash) checkpoint."""
        with self.tx() as db:
            prev, seq = ZERO, 0
            matched = checkpoint is None or checkpoint == (0, ZERO)
            for n, p, raw, h in db.execute('SELECT seq,prev,body,hash FROM events ORDER BY seq'):
                try: body = json.loads(raw)
                except (ValueError, TypeError): return False
                if not isinstance(body, dict) or n != seq + 1 or p != prev or body.get('seq') != n or body.get('prev') != p or body.get('instance') != self.instance or digest(body) != h:
                    return False
                seq, prev = n, h
                matched = matched or checkpoint == (seq, prev)
            return matched
