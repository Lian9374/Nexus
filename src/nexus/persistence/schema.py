"""SQLite migrations scoped to local Harness data."""

VERSION = 1
MIGRATION_1 = (
    """CREATE TABLE sessions(
        tenant TEXT NOT NULL, id TEXT NOT NULL, actor TEXT NOT NULL,
        agent TEXT NOT NULL, title TEXT NOT NULL, archived INTEGER NOT NULL DEFAULT 0,
        parent TEXT, updated TEXT NOT NULL, body TEXT NOT NULL,
        PRIMARY KEY(tenant,id), FOREIGN KEY(tenant,parent) REFERENCES sessions(tenant,id))""",
    "CREATE INDEX session_recent ON sessions(tenant,actor,updated DESC)",
    """CREATE TABLE runs(id TEXT PRIMARY KEY, tenant TEXT NOT NULL, session TEXT NOT NULL,
        state TEXT NOT NULL, agent TEXT NOT NULL, summary TEXT,
        FOREIGN KEY(tenant,session) REFERENCES sessions(tenant,id))""",
    """CREATE UNIQUE INDEX session_active ON runs(tenant,session) WHERE state IN
        ('reserved','created','running','waiting_for_model','waiting_for_tool')""",
    """CREATE TABLE messages(tenant TEXT NOT NULL, session TEXT NOT NULL, sequence INTEGER NOT NULL,
        id TEXT NOT NULL, run TEXT NOT NULL, body TEXT NOT NULL,
        PRIMARY KEY(tenant,session,sequence), UNIQUE(tenant,session,id),
        FOREIGN KEY(tenant,session) REFERENCES sessions(tenant,id),
        FOREIGN KEY(run) REFERENCES runs(id))""",
    """CREATE TABLE events(run TEXT NOT NULL, sequence INTEGER NOT NULL, id TEXT NOT NULL UNIQUE,
        body TEXT NOT NULL, PRIMARY KEY(run,sequence), FOREIGN KEY(run) REFERENCES runs(id))""",
    """CREATE TABLE checkpoints(run TEXT NOT NULL, sequence INTEGER NOT NULL, body TEXT NOT NULL,
        PRIMARY KEY(run,sequence), FOREIGN KEY(run,sequence) REFERENCES events(run,sequence))""",
    """CREATE TABLE journal(position INTEGER PRIMARY KEY, run TEXT NOT NULL, execution TEXT NOT NULL,
        body TEXT NOT NULL, FOREIGN KEY(run) REFERENCES runs(id))""",
    "CREATE INDEX journal_run ON journal(run,position)",
    """CREATE TABLE artifacts(id TEXT PRIMARY KEY, tenant TEXT NOT NULL, session TEXT NOT NULL,
        actor TEXT NOT NULL, data BLOB NOT NULL,
        FOREIGN KEY(tenant,session) REFERENCES sessions(tenant,id))""",
    "CREATE INDEX artifacts_scope ON artifacts(tenant,actor)",
)
