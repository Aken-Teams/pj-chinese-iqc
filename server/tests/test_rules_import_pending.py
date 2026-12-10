"""What a site still has to answer is the server's to say, not a browser's.

The unanswered rows were kept in localStorage and replayed on open. That made
them one machine's property — a colleague opening the same screen saw nothing
to finish — and a snapshot, so the panel kept describing the sheet as it had
been before the importer was fixed, with no way out of it.

The sheet itself is the record. It was being deleted at the end of every
import, including the ones that left rows unanswered, which is what made the
rows unreachable and forced the browser copy in the first place. It is kept now
while anything in it is unanswered, and the pending list is rebuilt from it
against the database whenever it is asked for — so it is the same for everyone
at the site, it survives a refresh, and it shrinks by itself as the products it
was waiting for come into being.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.routers.rules import _NEEDS_ANSWER  # noqa: E402


class TestWhatCountsAsOutstanding:

    def test_only_what_a_person_can_settle(self):
        """A row the system can file by itself is not a question.

        new_param_heading is imported, but under a datasheet heading that a
        person still renames once CP data arrives; the preview shows it as
        needing attention, so it stays outstanding (2026-12-10)."""
        assert set(_NEEDS_ANSWER) == {
            'no_product_id', 'no_vendor', 'no_cp_param', 'no_param_match',
            'new_param_heading'}

    def test_an_importable_row_is_not_outstanding(self):
        for status in ('ready', 'update_existing', 'auto_create', 'new_param'):
            assert status not in _NEEDS_ANSWER


class TestTheSheetIsKeptWhileAnythingIsUnanswered:

    def test_the_import_only_deletes_on_a_clean_run(self):
        """Read off the source: the sheet is re-read against the database after
        the import and deleted only when nothing in it still needs an answer.
        Not `skipped`: the client confirms only the importable rows, so it was
        0 even with unanswered rows left in the sheet."""
        here = os.path.dirname(os.path.abspath(__file__))
        src = open(os.path.join(here, '..', 'app', 'routers', 'rules.py'),
                   encoding='utf-8').read()
        assert 'if skipped == 0 and req.file_path' not in src
        assert 'if not any(r["status"] in _NEEDS_ANSWER for r in still):' in src

    def test_the_pending_endpoint_exists(self):
        src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                '..', 'app', 'routers', 'rules.py'), encoding='utf-8').read()
        assert '@router.get("/import-pending"' in src


class TestWhoSeesTheOutstandingList:
    """It belongs to the site, and an administrator has no site of their own.

    Asking for it without naming a site returned nothing for an admin, which is
    the account that spends the most time looking at every plant — so the badge
    was simply never there, and that read as "it disappears when I refresh".
    """

    def test_the_source_scopes_by_site_then_falls_back_to_all(self):
        here = os.path.dirname(os.path.abspath(__file__))
        src = open(os.path.join(here, '..', 'app', 'routers', 'rules.py'),
                   encoding='utf-8').read()
        # A named site wins, then the user's own, then — only for an account
        # that may see every site — everything on disk.
        assert 'if site and can_see_all_domains(user):' in src
        assert 'elif user.domain:' in src
        assert 'elif can_see_all_domains(user):' in src
        assert 'wanted = None' in src

    def test_a_site_user_without_a_site_gets_nothing(self):
        """Not a licence to see every plant: that branch is guarded on
        can_see_all_domains, and the one after it returns None."""
        here = os.path.dirname(os.path.abspath(__file__))
        src = open(os.path.join(here, '..', 'app', 'routers', 'rules.py'),
                   encoding='utf-8').read()
        i = src.index('elif can_see_all_domains(user):\n        wanted = None')
        assert 'else:\n        return None' in src[i:i + 200]

    def test_the_sheet_carries_its_site(self):
        from app.routers.rules import _sheet_path
        path = _sheet_path('PJXZ', 'spec.xlsx')
        assert os.path.basename(path) == 'rules_import_PJXZ__spec.xlsx'
        # Two sites sending a sheet of the same name no longer collide.
        assert _sheet_path('WXPJ', 'spec.xlsx') != path
