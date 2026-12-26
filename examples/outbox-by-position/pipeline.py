"""Order changes travel from checkout to the warehouse through an outbox table.

An invented example. The first design has three failures, and the page next to
this file shows them. Each loop is split into its steps, so that replay.py can
stop between any two of them.
"""

SCHEMA = """
create table orders (id int primary key, status text not null, version int not null);
create table outbox (
    id       bigint generated always as identity primary key,
    order_id int not null,
    status   text not null,
    version  int not null,
    sent_at  timestamptz
);
create table relay_position (last_id bigint not null);
insert into relay_position values (0);
create table warehouse (
    order_id int primary key,
    status   text not null,
    version  int not null,
    boxes    int not null
);
"""


# Checkout app. Two instances run this.
def change_order(db, order_id, status):
    """Write the order and its outbox row. The caller commits both together."""
    version = db.execute(
        """insert into orders values (%s, %s, 1)
           on conflict (id) do update set status = excluded.status, version = orders.version + 1
           returning version""",
        (order_id, status),
    ).fetchone()[0]
    return db.execute(
        "insert into outbox (order_id, status, version) values (%s, %s, %s) returning id",
        (order_id, status, version),
    ).fetchone()[0]


# Relay, first design: read, send each row, then save the position.
def read_after_position(db):
    return db.execute(
        """select id, order_id, status, version from outbox
           where id > (select last_id from relay_position)
           order by id limit 10"""
    ).fetchall()


def save_position(db, rows):
    db.execute("update relay_position set last_id = %s", (rows[-1][0],))


# Relay with the fix: read, send each row, then mark the rows as sent.
def read_unsent(db):
    return db.execute(
        """select id, order_id, status, version from outbox
           where sent_at is null
           order by id limit 10"""
    ).fetchall()


def mark_sent(db, rows):
    db.execute("update outbox set sent_at = now() where id = any(%s)", ([r[0] for r in rows],))


# Worker, first design: receive, write, commit, then delete the message.
def write_always(db, row):
    _, order_id, status, version = row
    db.execute(
        """insert into warehouse values (%(id)s, %(status)s, %(v)s, %(box)s)
           on conflict (order_id) do update
           set status = excluded.status, version = excluded.version,
               boxes = warehouse.boxes + excluded.boxes""",
        {"id": order_id, "status": status, "v": version, "box": int(status == "paid")},
    )


# Worker with the fix: write only a newer version, and set the boxes instead of adding.
def write_if_newer(db, row):
    _, order_id, status, version = row
    db.execute(
        """insert into warehouse values (%(id)s, %(status)s, %(v)s, %(box)s)
           on conflict (order_id) do update
           set status = excluded.status, version = excluded.version,
               boxes = excluded.boxes
           where excluded.version > warehouse.version""",
        {"id": order_id, "status": status, "v": version, "box": int(status == "paid")},
    )
