from odoo.tests.common import TransactionCase
from odoo.tools import mute_logger

from odoo.addons.queue_job.controllers.main import RunJobController


class TestCompletionCallback(TransactionCase):
    """The with_delay(callback=...) callback fires on both success and failure."""

    def _completion_logs(self):
        return self.env["ir.logging"].search([("func", "=", "_record_completion")])

    @mute_logger("odoo.addons.queue_job.controllers.main")
    def test_callback_fires_on_done_and_failed(self):
        # Historical entries may survive test rollback if a prior run committed
        # them from a separate cursor (the runner's failure path). Start clean.
        self._completion_logs().unlink()
        record = self.env["test.queue.job"].create({"name": "cb"})

        # 1. with_delay(callback=...) — job driven to DONE through the real
        #    runner. The callback fires from set_done().
        done_job = record.with_delay(callback="_record_completion").no_description()
        RunJobController._runjob(self.env, done_job)
        self.assertEqual(done_job.db_record().state, "done")

        # 2. Same API — the callback must also fire on FAILED. set_failed is what
        #    the runner calls on failure, so exercise it directly (the runner
        #    wraps it in a separate cursor that is not observable in test mode).
        failed_job = record.with_delay(callback="_record_completion").no_description()
        failed_job.set_failed(exc_info="Traceback...\nValueError: boom")
        self.assertEqual(failed_job.state, "failed")

        # The callback ran for every terminal job and observed the real state.
        logs = self._completion_logs()
        states = logs.mapped("level")
        detail = "\n".join(f"{log.level}: {log.message}" for log in logs)
        self.assertEqual(
            len(logs), 2, f"callback should fire once per terminal job:\n{detail}"
        )
        self.assertEqual(states.count("done"), 1)
        self.assertEqual(states.count("failed"), 1)
        failed_log = logs.filtered(lambda log: log.level == "failed")
        self.assertIn("has_exc=True", failed_log.message)

    @mute_logger("odoo.addons.queue_job.controllers.main")
    def test_callback_is_persisted_and_reloaded(self):
        # The callback survives the store/reload round-trip: a job loaded from
        # its DB record (as the runner always does) still carries the callback.
        record = self.env["test.queue.job"].create({"name": "cb"})
        job = record.with_delay(callback="_record_completion").no_description()
        self.assertEqual(job.db_record().callback, "_record_completion")

        from odoo.addons.queue_job.job import Job

        reloaded = Job.load(self.env, job.uuid)
        self.assertEqual(reloaded.callback, "_record_completion")
