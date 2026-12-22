-- Версия 1. В рабочей базе DDL выполняет владелец, приложение получает отдельные права.
CREATE TABLE IF NOT EXISTS account (
 id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 login TEXT NOT NULL UNIQUE CHECK(length(login) BETWEEN 3 AND 50),
 password_hash TEXT NOT NULL,
 role TEXT NOT NULL CHECK(role IN ('reader','librarian','admin')),
 enabled BOOLEAN NOT NULL DEFAULT TRUE,
 must_change BOOLEAN NOT NULL DEFAULT FALSE
);
CREATE TABLE IF NOT EXISTS reader (
 id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 account_id BIGINT NOT NULL UNIQUE REFERENCES account(id),
 card_no TEXT NOT NULL UNIQUE CHECK(length(trim(card_no)) > 0),
 full_name TEXT NOT NULL CHECK(length(trim(full_name)) > 0),
 valid_to DATE NOT NULL
);
CREATE TABLE IF NOT EXISTS edition (
 id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 title TEXT NOT NULL CHECK(length(trim(title)) > 0),
 authors TEXT NOT NULL,
 year SMALLINT CHECK(year BETWEEN 1 AND 9999),
 isbn TEXT
);
CREATE TABLE IF NOT EXISTS copy (
 id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 edition_id BIGINT NOT NULL REFERENCES edition(id),
 inv_no TEXT NOT NULL UNIQUE CHECK(length(trim(inv_no)) > 0),
 shelf TEXT NOT NULL,
 received DATE NOT NULL,
 retired DATE,
 act_no TEXT,
 CHECK((retired IS NULL) = (act_no IS NULL)),
 CHECK(retired IS NULL OR retired >= received)
);
CREATE TABLE IF NOT EXISTS hold (
 id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 copy_id BIGINT NOT NULL REFERENCES copy(id),
 reader_id BIGINT NOT NULL REFERENCES reader(id),
 created_at TIMESTAMPTZ NOT NULL,
 expires_at TIMESTAMPTZ NOT NULL CHECK(expires_at > created_at),
 closed_at TIMESTAMPTZ,
 reason TEXT CHECK(reason IN ('issued','cancelled','expired')),
 CHECK((closed_at IS NULL) = (reason IS NULL)),
 CHECK(closed_at IS NULL OR closed_at >= created_at)
);
CREATE TABLE IF NOT EXISTS loan (
 id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 copy_id BIGINT NOT NULL REFERENCES copy(id),
 reader_id BIGINT NOT NULL REFERENCES reader(id),
 issued_by BIGINT NOT NULL REFERENCES account(id),
 returned_by BIGINT REFERENCES account(id),
 issued_at TIMESTAMPTZ NOT NULL,
 due_on DATE NOT NULL,
 returned_at TIMESTAMPTZ,
 CHECK((returned_at IS NULL) = (returned_by IS NULL)),
 CHECK(returned_at IS NULL OR returned_at >= issued_at)
);
CREATE TABLE IF NOT EXISTS web_session (
 id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 account_id BIGINT NOT NULL REFERENCES account(id),
 token_hash TEXT NOT NULL UNIQUE,
 expires_at TIMESTAMPTZ NOT NULL,
 revoked_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS audit_event (
 id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 actor_id BIGINT REFERENCES account(id),
 at TIMESTAMPTZ NOT NULL,
 action TEXT NOT NULL,
 target TEXT NOT NULL,
 outcome TEXT NOT NULL,
 request_id UUID NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_hold ON hold(copy_id) WHERE closed_at IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS one_active_loan ON loan(copy_id) WHERE returned_at IS NULL;
CREATE INDEX IF NOT EXISTS hold_reader ON hold(reader_id,closed_at);
CREATE INDEX IF NOT EXISTS loan_reader ON loan(reader_id,returned_at);
CREATE INDEX IF NOT EXISTS edition_copies ON copy(edition_id);
CREATE INDEX IF NOT EXISTS session_account ON web_session(account_id);
CREATE INDEX IF NOT EXISTS audit_lookup ON audit_event(action,target,at);
CREATE INDEX IF NOT EXISTS audit_request ON audit_event(request_id);
CREATE INDEX IF NOT EXISTS hold_expiry ON hold(expires_at) WHERE closed_at IS NULL;
