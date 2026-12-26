"""Verify native phase receipts using only synthetic T3 projections."""
import hashlib
import json
import sqlite3
import unittest

from zstack.local_t3 import phase_answer


P = "orchestration_v2_projection_"
QUESTION = "请选择下一阶段。"
OPTIONS = ("先核对原件", "继续当前对照")
OPENED = "2026-01-01T00:00:01Z"
CREATED = "2099-01-01T00:00:01Z"
CLOSED = "2099-01-01T00:00:02Z"
RESOLVED = "2099-01-01T00:00:03Z"
OPENING_TEXT = "请整理对照范围。"
CORRECTION = "请先暂停。"


def add_phase_answer(db, parent, *, run, question, options, choice=0, request_ordinal=3,
                     answer_ordinal=4, request_id="request-1", answer_run=None,
                     created_at=CREATED, resolved_at=RESOLVED, live=False):
    """Add a native receipt to a synthetic test_daily-style projection."""
    for name, columns in (
        ("turn_items", ("turn_item_id", "node_id", "provider_thread_id", "provider_turn_id")),
        ("runtime_requests", ("runtime_request_id", "node_id", "provider_turn_id", "kind",
                              "created_at", "payload_json")),
    ):
        if name == "runtime_requests":
            db.execute(f"CREATE TABLE IF NOT EXISTS {P}runtime_requests(thread_id,status,resolved_at)")
        existing = {row[1] for row in db.execute(f"PRAGMA table_info({P}{name})")}
        for column in columns:
            if column not in existing:
                db.execute(f"ALTER TABLE {P}{name} ADD COLUMN {column} TEXT")

    provider_thread, position = db.execute(
        f"SELECT provider_thread_id,ordinal FROM {P}runs WHERE thread_id=? AND run_id=?",
        (parent, run)).fetchone()
    provider_turn = "provider-turn-" + run
    node, item_id = "node-" + request_id, "item-" + request_id
    message_id = "async-answer:" + request_id
    if answer_run is not None and answer_run != run:
        db.execute(f"UPDATE {P}runs SET status='completed',completed_at=? WHERE thread_id=? AND run_id=?",
                   (CLOSED, parent, run))
        db.execute(f"""
            INSERT INTO {P}runs(thread_id,run_id,ordinal,status,requested_at,completed_at,
                               provider,provider_thread_id,payload_json)
            VALUES (?,?,?,'running',?,NULL,'codex',?,?)
        """, (parent, answer_run, position + 1, resolved_at, provider_thread,
              json.dumps(dict(userMessageId=message_id))))
    else:
        answer_run = run

    selected = options[choice]
    item = dict(id=item_id, nodeId=node, threadId=parent, runId=run, providerThreadId=provider_thread,
                providerTurnId=provider_turn, nativeItemRef=dict(driver="codex", strength="strong",
                                                               nativeId=item_id),
                ordinal=request_ordinal, type="user_input_request", status="completed",
                requestId=request_id, responseMode="message", questions=[dict(id="0", header="Question",
                    question=question, options=[dict(label=option, description=option) for option in options])],
                questionAnswer=dict(requestId=request_id, questionTextById={"0": question},
                                    answers={"0": selected}, attachmentsByQuestionId={}))
    field = "0"
    if live:
        del item["responseMode"]
        field = "research_choice"
        item["questions"][0].update(id=field,header="方向")
        for index, option in enumerate(item["questions"][0]["options"]):
            option["description"] = ("保存选择供下次核对。","原有记录不变。")[index]
        item["questionAnswer"].update(questionTextById={field:question},answers={field:selected})
    db.execute(f"""
        INSERT INTO {P}turn_items(thread_id,run_id,ordinal,type,status,payload_json,
                                 turn_item_id,node_id,provider_thread_id,provider_turn_id)
        VALUES (?,?,?,'user_input_request','completed',?,?,?,?,?)
    """, (parent, run, request_ordinal, json.dumps(item), item_id, node, provider_thread, provider_turn))
    runtime = dict(id=request_id, nodeId=node, providerTurnId=provider_turn, kind="user_input", status="resolved",
                   createdAt=created_at, resolvedAt=resolved_at, answers={field: selected},
                   responseCapability=dict(type="live",providerSessionId="native") if live else dict(type="message"))
    db.execute(f"""
        INSERT INTO {P}runtime_requests(runtime_request_id,thread_id,node_id,provider_turn_id,kind,status,
                                       created_at,resolved_at,payload_json)
        VALUES (?,?,?,?,'user_input','resolved',?,?,?)
    """, (request_id, parent, node, provider_turn, created_at, resolved_at, json.dumps(runtime)))
    meta = _add_message(db, parent, answer_run, message_id, question + "\n" + selected, at=resolved_at)
    if answer_run == run:
        answer = dict(meta, messageId=message_id, inputIntent="steer", status="completed",
                      type="user_message", ordinal=answer_ordinal, providerTurnId=provider_turn)
        db.execute(f"""
            INSERT INTO {P}turn_items(thread_id,run_id,ordinal,type,status,payload_json,
                                     provider_thread_id,provider_turn_id)
            VALUES (?,?,?,'user_message','completed',?,?,?)
        """, (parent, run, answer_ordinal, json.dumps(answer), provider_thread, provider_turn))
    return message_id


def _add_message(db, parent, run, message_id, text, *, at=OPENED, source="web", creator="user"):
    meta = dict(threadId=parent, runId=run, creationSource=source, createdBy=creator)
    message = dict(meta, id=message_id, role="user", streaming=False, text=text)
    db.execute(f"INSERT INTO {P}messages VALUES (?,?,?,'user',0,?,?)",
               (parent, run, message_id, at, json.dumps(message)))
    return meta


class PhaseReceiptTests(unittest.TestCase):
    def setUp(self):
        db = self.db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript(f"""
            CREATE TABLE {P}threads(thread_id,active_provider_thread_id);
            CREATE TABLE {P}runs(thread_id,run_id,ordinal,status,requested_at,completed_at,
                                provider,provider_thread_id,payload_json);
            CREATE TABLE {P}turn_items(thread_id,run_id,ordinal,type,status,payload_json);
            CREATE TABLE {P}messages(thread_id,run_id,message_id,role,streaming,created_at,payload_json);
            INSERT INTO {P}threads VALUES ('parent','provider-thread');
            INSERT INTO {P}runs VALUES ('parent','r',1,'running','{OPENED}',NULL,'codex',
                                      'provider-thread','{{"userMessageId":"original"}}');
        """)
        _add_message(db, "parent", "r", "original", OPENING_TEXT)

    def add_answer(self, **kwargs):
        return add_phase_answer(self.db, "parent", run="r", question=QUESTION, options=OPTIONS, **kwargs)

    def receipt(self, **kwargs):
        text = CORRECTION if kwargs.get("steer") else OPENING_TEXT
        props = dict(run="r", steer=None, question=QUESTION, options=OPTIONS, since="2026-01-01T00:00:01.000Z",
                     origin_digest=hashlib.sha256(text.encode("utf-8")).hexdigest())
        return phase_answer(self.db, "parent", **(props | kwargs))

    def add_input(self, ordinal, *, run="r", intent="steer", source="mobile", creator="user", text=CORRECTION):
        message_id = "original" if intent == "turn_start" else f"steer-{ordinal}"
        if intent != "turn_start":
            _add_message(self.db, "parent", run, message_id, text, source=source, creator=creator)
        item = dict(threadId="parent", runId=run, creationSource=source, createdBy=creator,
                    type="user_message", status="completed", ordinal=ordinal, messageId=message_id,
                    inputIntent=intent)
        self.db.execute(f"""
            INSERT INTO {P}turn_items(thread_id,run_id,ordinal,type,status,payload_json)
            VALUES ('parent',?,?,'user_message','completed',?)
        """, (run, ordinal, json.dumps(item)))

    def test_same_run_returns_choice_index_and_message_id_read_only(self):
        self.add_input(1, intent="turn_start", source="web")
        message = self.add_answer(choice=1)
        self.db.execute("PRAGMA query_only=ON")
        self.assertEqual(self.receipt(), (1, message))
        self.assertIsNone(self.receipt(question=QUESTION + "不同"))
        self.assertIsNone(self.receipt(options=OPTIONS[::-1]))
        self.assertIsNone(self.receipt(options=(OPTIONS[0], OPTIONS[0])))

    def test_native_live_question_joins_by_its_real_key_and_exact_option_labels(self):
        message = self.add_answer(live=True)
        self.assertEqual(self.receipt(),(0,message))
        for change in (
            f"UPDATE {P}runtime_requests SET payload_json=json_set(payload_json,'$.responseCapability.type','message')",
            f"UPDATE {P}turn_items SET payload_json=json_set(payload_json,'$.questions[0].id','another') WHERE type='user_input_request'",
            f"UPDATE {P}turn_items SET payload_json=json_set(payload_json,'$.questions[0].options[0].label','different') WHERE type='user_input_request'",
            f"UPDATE {P}runtime_requests SET payload_json=json_set(payload_json,'$.answers.research_choice','different')",
            f"UPDATE {P}messages SET payload_json=json_set(payload_json,'$.createdBy','agent') WHERE message_id<>'original'",
        ):
            self.db.execute("SAVEPOINT wrong")
            self.db.execute(change)
            self.assertIsNone(self.receipt())
            self.db.execute("ROLLBACK TO wrong")
            self.db.execute("RELEASE wrong")

    def test_completed_receipt_needs_recovery_and_must_predate_completion(self):
        message = self.add_answer(live=True)
        self.db.execute(f"UPDATE {P}runs SET status='completed',completed_at='2099-01-01T00:00:04Z'")
        self.assertIsNone(self.receipt())
        self.assertEqual(self.receipt(completed=True),(0,message))
        self.db.execute(f"UPDATE {P}runs SET completed_at='2099-01-01T00:00:01Z'")
        self.assertIsNone(self.receipt(completed=True))
        self.db.execute(f"UPDATE {P}runs SET status='interrupted',completed_at='2099-01-01T00:00:05Z'")
        self.assertIsNone(self.receipt(completed=True))

    def test_receipt_must_be_newer_than_proposal_and_bind_its_original_input(self):
        message = self.add_answer()
        self.assertEqual(self.receipt(since="2099-01-01T00:00:01.000Z"), (0, message))
        self.assertIsNone(self.receipt(since="2099-01-01T00:00:01.001Z"))
        self.assertIsNone(self.receipt(since="2099-01-01T00:00:01+00:00"))
        self.assertIsNone(self.receipt(origin_digest="0" * 64))
        self.db.execute(f"""
            UPDATE {P}messages SET payload_json=json_set(payload_json,'$.text','edited') WHERE message_id='original'
        """)
        self.assertIsNone(self.receipt())

    def test_proposal_from_steer_must_immediately_precede_the_native_answer(self):
        self.add_input(2)
        message = self.add_answer()
        self.assertEqual(self.receipt(steer=2), (0, message))
        self.assertIsNone(self.receipt())
        self.add_input(5)
        self.assertIsNone(self.receipt(steer=2))

    def test_question_before_proposal_or_an_intervening_steer_is_rejected(self):
        self.add_answer(answer_ordinal=5)
        self.add_input(4)
        self.assertIsNone(self.receipt())
        self.assertIsNone(self.receipt(steer=4))

    def test_exact_text_without_native_async_identity_is_rejected(self):
        self.add_input(4, text=QUESTION + "\n" + OPTIONS[0])
        self.assertIsNone(self.receipt())
        self.db.execute(f"DELETE FROM {P}turn_items")
        self.db.execute(f"DELETE FROM {P}messages WHERE message_id='steer-4'")
        message = self.add_answer()
        self.db.execute(f"""UPDATE {P}messages SET message_id='ordinary',payload_json=json_set(payload_json,'$.id','ordinary')
                           WHERE message_id=?""", (message,))
        self.db.execute(f"""UPDATE {P}turn_items SET payload_json=json_set(payload_json,'$.messageId','ordinary')
                           WHERE type='user_message'""")
        self.assertIsNone(self.receipt())

    def test_inconsistent_or_nonhuman_projection_is_rejected(self):
        message = self.add_answer()
        self.assertEqual(self.receipt(), (0, message))
        cases = (
            ("runtime unresolved", f"UPDATE {P}runtime_requests SET status='pending',resolved_at=NULL"),
            ("runtime choice mismatch", f"UPDATE {P}runtime_requests SET payload_json=json_set(payload_json,'$.answers.0','other')"),
            ("runtime wrong provider turn", f"UPDATE {P}runtime_requests SET provider_turn_id='previous'"),
            ("runtime wrong node", f"UPDATE {P}runtime_requests SET node_id='other'"),
            ("request unresolved", f"UPDATE {P}turn_items SET status='pending' WHERE type='user_input_request'"),
            ("request wrong question id", f"""UPDATE {P}turn_items SET payload_json=json_set(payload_json,'$.questions[0].id','1')
                                               WHERE type='user_input_request'"""),
            ("misleading option description", f"""UPDATE {P}turn_items SET payload_json=json_set(payload_json,
                                          '$.questions[0].options[0].description','other') WHERE type='user_input_request'"""),
            ("weak request provenance", f"""UPDATE {P}turn_items SET payload_json=json_set(payload_json,
                                          '$.nativeItemRef.strength','weak') WHERE type='user_input_request'"""),
            ("paired wrong answer turn", f"UPDATE {P}turn_items SET provider_turn_id='wrong' WHERE type='user_message'"),
            ("nonhuman answer item", f"""UPDATE {P}turn_items SET payload_json=json_set(payload_json,
                                               '$.creationSource','server') WHERE type='user_message'"""),
            ("model answer", f"""UPDATE {P}messages SET payload_json=json_set(payload_json,'$.createdBy','agent')
                                      WHERE message_id LIKE 'async-answer:%'"""),
            ("answer text mismatch", f"""UPDATE {P}messages SET payload_json=json_set(payload_json,'$.text','other')
                                         WHERE message_id LIKE 'async-answer:%'"""),
            ("malformed request", f"UPDATE {P}turn_items SET payload_json='bad' WHERE type='user_input_request'"),
            ("missing runtime projection", f"DROP TABLE {P}runtime_requests"),
        )
        for name, statement in cases:
            with self.subTest(name=name):
                self.db.execute("SAVEPOINT malformed")
                self.db.execute(statement)
                self.assertIsNone(self.receipt())
                self.db.execute("ROLLBACK TO malformed")
                self.db.execute("RELEASE malformed")

    def test_ambiguous_request_and_replayed_answer_are_rejected(self):
        self.add_answer()
        self.db.execute("SAVEPOINT duplicate")
        self.db.execute(f"INSERT INTO {P}turn_items SELECT * FROM {P}turn_items WHERE type='user_input_request'")
        self.assertIsNone(self.receipt())
        self.db.execute("ROLLBACK TO duplicate")
        self.db.execute(f"""
            INSERT INTO {P}turn_items SELECT thread_id,'previous',ordinal,type,status,payload_json,
                                           'replayed-item',node_id,provider_thread_id,provider_turn_id
            FROM {P}turn_items WHERE type='user_input_request'
        """)
        self.assertIsNone(self.receipt())
        self.db.execute("ROLLBACK TO duplicate")
        self.db.execute(f"INSERT INTO {P}runtime_requests SELECT * FROM {P}runtime_requests")
        self.assertIsNone(self.receipt())
        self.db.execute("ROLLBACK TO duplicate")
        self.db.execute(f"""
            INSERT INTO {P}messages SELECT thread_id,'previous',message_id,role,streaming,created_at,payload_json
            FROM {P}messages WHERE message_id LIKE 'async-answer:%'
        """)
        self.assertIsNone(self.receipt())

    def test_cross_run_requires_immediate_successor_opened_by_the_linked_answer(self):
        message = self.add_answer(choice=1, answer_run="next")
        self.assertEqual(self.receipt(), (1, message))
        self.assertIsNone(self.receipt(run="next"))
        for statement in (
            f"UPDATE {P}runs SET ordinal=3 WHERE run_id='next'",
            f"UPDATE {P}runs SET status='interrupted' WHERE run_id='r'",
            f"UPDATE {P}runs SET completed_at='2026-02-01T00:00:00Z' WHERE run_id='r'",
            f"UPDATE {P}runs SET provider_thread_id='other' WHERE run_id='r'",
        ):
            with self.subTest(statement=statement):
                self.db.execute("SAVEPOINT changed")
                self.db.execute(statement)
                self.assertIsNone(self.receipt())
                self.db.execute("ROLLBACK TO changed")
                self.db.execute("RELEASE changed")
        self.add_input(5, run="next")
        self.assertIsNone(self.receipt())

    def test_cross_run_with_later_origin_correction_is_rejected(self):
        self.add_answer(answer_run="next")
        self.add_input(5)
        self.assertIsNone(self.receipt())
        self.assertIsNone(self.receipt(steer=5))

    def test_correction_with_missing_turn_item_is_rejected(self):
        message = self.add_answer()
        self.assertEqual(self.receipt(), (0, message))
        _add_message(self.db, "parent", "r", "unprojected", CORRECTION)
        self.assertIsNone(self.receipt())


if __name__ == "__main__":
    unittest.main()
