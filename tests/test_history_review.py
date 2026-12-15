import json

import pytest

from mishmish import experience, handoff, history_review as review, learning, skills
from mishmish.brains import BrainSpec

ITEMS = [
    dict(type='preference', title='Short replies', body='Prefers concise replies'),
    dict(type='lesson', title='Run tests', body='Run the project tests before release'),
    dict(type='skill', title='release-check', description='Before releasing this project',
         body='## Steps\n1. Run the tests.\n2. Check the output.\n\n## Check\nAll tests pass.'),
]


def talk(ws):
    handoff.append(ws, 'terminal', 'user', 'I prefer short replies')
    handoff.append(ws, 'terminal', 'assistant', 'Understood')


@pytest.fixture(autouse=True)
def ready(ws):
    (ws.root / 'BOOTSTRAP.md').unlink(missing_ok=True)
    ws.save_config({'learning': {'history_offer': None}})  # simulate a project from before the feature


@pytest.mark.parametrize('choice', ['later', 'skip', ''])
def test_offer_remembers_choice_and_never_runs_a_brain(ws, choice):
    assert not review.should_offer(ws)
    talk(ws)
    assert review.should_offer(ws)
    review.offer(ws, lambda _: choice, lambda _: None)
    assert not review.should_offer(ws)
    assert not learning.preferences(ws) and not experience.own_lessons(ws)


def test_no_offer_during_bootstrap_or_learning_off(ws):
    talk(ws)
    ws.save_config({'learning': {'mode': 'off'}})
    assert not review.should_offer(ws)
    ws.save_config({'learning': {'mode': 'verbose'}})
    (ws.root / 'BOOTSTRAP.md').write_text('Welcome', encoding="utf-8")
    assert not review.should_offer(ws)


def test_active_and_archived_chats_are_included_and_bounded(ws):
    talk(ws)
    folder = ws.sessions_dir / 'archive' / 'old'
    folder.mkdir(parents=True)
    (folder / 'session.log.jsonl').write_text('\n'.join(json.dumps(i) for i in [
        dict(role='user', text='old question', ts=1), dict(role='assistant', text='old answer', ts=2)]), encoding="utf-8")
    found = review.windows(ws)
    assert len(found) == 2 and found[0][1][0]['text'] == 'old question'
    for i in range(60):
        handoff.append(ws, 'terminal', 'user', f'Question {i}')
        handoff.append(ws, 'terminal', 'assistant', 'Answer')
    assert len(review.windows(ws)) == learning.MAX_HISTORY_WINDOWS


def test_proposals_are_not_saved_as_knowledge(ws):
    talk(ws)

    class Backend:
        def run_turn(self, prompt, state, channel, emit):
            assert 'I prefer short replies' in prompt
            assert 'Use no tools' in self.system_text('learning')
            return json.dumps(ITEMS)

    found = review.propose(ws, BrainSpec('codex', 'codex'), lambda _: None, lambda *a: Backend())
    assert len(found) == 3
    assert not learning.preferences(ws) and not experience.own_lessons(ws) and not skills.all_skills(ws)


def test_only_selected_items_are_saved_and_existing_skills_are_kept(ws):
    assert review.save_selected(ws, ITEMS, [1, 2]) == 2
    assert not learning.preferences(ws)
    assert experience.own_lessons(ws)[0].title == 'Run tests'
    original = skills.get(ws, 'release-check').read()
    assert review.save_selected(ws, ITEMS, [1, 2]) == 0
    assert skills.get(ws, 'release-check').read() == original


def test_later_keeps_draft_then_selection_resumes_without_brain(ws):
    path = ws.root / 'history-suggestions.json'
    path.write_text(json.dumps(ITEMS), encoding="utf-8")
    review.review(ws, lambda _: 'later', lambda _: None)
    assert path.exists() and not skills.all_skills(ws)
    answers = iter(['999', '1,3'])
    review.review(ws, lambda _: next(answers), lambda _: None)
    assert not path.exists()
    assert learning.preferences(ws) and skills.all_skills(ws) and not experience.own_lessons(ws)


def test_none_discards_without_saving(ws):
    path = ws.root / 'history-suggestions.json'
    path.write_text(json.dumps(ITEMS), encoding="utf-8")
    review.review(ws, lambda _: 'none', lambda _: None)
    assert not path.exists() and not learning.preferences(ws) and not skills.all_skills(ws)


def test_generation_failure_saves_nothing_and_can_retry(ws, monkeypatch):
    talk(ws)
    monkeypatch.setattr(learning, 'main_spec', lambda _: BrainSpec('codex', 'codex'))

    def fail(*args):
        raise RuntimeError('offline')

    monkeypatch.setattr(review, 'propose', fail)
    said = []
    review.review(ws, lambda _: 'yes', said.append)
    assert any('could not finish' in s for s in said)
    assert not learning.preferences(ws)
    assert not (ws.root / 'history-suggestions.json').exists()


def test_bad_or_secret_suggestions_are_rejected():
    assert review.candidates(json.dumps([
        dict(type='lesson', title='Key', body='sk-abcdefghijklmnopqrstuvwxyz123456'),
        dict(type='skill', title='Incomplete', body='Do something'),
        dict(type='unexpected', title='No', body='No'),
    ])) == []
    with pytest.raises(ValueError):
        review.candidates('{}')


def test_drafts_keep_all_batches_not_only_first_six(ws):
    items = [dict(type='lesson', title=f'Lesson {n}', body='Do this next time') for n in range(20)]
    assert len(review.candidates(json.dumps(items))) == 20


def test_terminal_command_opens_review_instead_of_sending_to_brain(ws, monkeypatch):
    from types import SimpleNamespace
    from mishmish.channels import terminal

    seen = []
    monkeypatch.setattr(review, 'review', lambda w, ask, say: seen.append(w))
    lines = iter(['/learn history', '/quit'])
    monkeypatch.setattr('builtins.input', lambda _: next(lines))
    terminal._chat(SimpleNamespace(ws=ws), None)
    assert seen == [ws]


def test_review_choice_starts_review_once(ws, monkeypatch):
    talk(ws)
    seen = []
    monkeypatch.setattr(review, 'review', lambda *args: seen.append(args[0]))
    review.offer(ws, lambda _: 'review', lambda _: None)
    assert seen == [ws] and not review.should_offer(ws)


def test_new_projects_do_not_get_the_migration_offer(tmp_path):
    from mishmish.workspace import Workspace

    fresh = Workspace.create(tmp_path / 'new')
    (fresh.root / 'BOOTSTRAP.md').unlink(missing_ok=True)
    talk(fresh)
    assert not review.should_offer(fresh)


def test_the_review_suggests_from_project_docs_and_says_where_from(ws):
    (ws.project_root / ".git").mkdir()
    (ws.project_root / "CLAUDE.md").write_text("Always run make check before committing.", encoding="utf-8")
    (ws.project_root / "README.md").write_text("A tool.", encoding="utf-8")
    replies = iter([
        '[{"type":"preference","title":"Checks first","body":"Run make check before committing"}]',
        '[{"type":"preference","title":"Loves pip","body":"from a README"},'
        '{"type":"lesson","title":"It is a tool","body":"Read the README first","from":"made up"}]',
    ])

    class Backend:
        prompts = []

        def run_turn(self, prompt, *a):
            self.prompts.append(prompt)
            return next(replies, "[]")

    backend = Backend()
    items = review.propose(ws, BrainSpec("codex", "codex"), lambda *_: None, lambda *a: backend)
    assert [(i["type"], i["title"], i.get("from")) for i in items] == [
        ("preference", "Checks first", "CLAUDE.md"), ("lesson", "It is a tool", "README.md")]
    assert 'for-agents="yes"' in backend.prompts[0] and 'for-agents="no"' in backend.prompts[1]
    assert not learning.unread_docs(ws)  # reviewed: live learning won't read them again
    review.save_selected(ws, items, [1])
    assert experience.own_lessons(ws)[0].tags == ["learned-from-docs"]
