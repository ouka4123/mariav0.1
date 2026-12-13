"""Run the durable import queue worker (polling or webhook ingestion)."""
import time

from django.core.management.base import BaseCommand

from apps.importer.services.jobs import run_due_jobs


class Command(BaseCommand):
    help = "Process queued Telegram import jobs with retries."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Process due jobs and exit.")
        parser.add_argument("--sleep", type=float, default=2.0)

    def handle(self, *args, **options):
        self.stdout.write(self.style.SUCCESS("Importer worker started."))
        try:
            while True:
                results = run_due_jobs(limit=10)
                for job, ok, drafts in results:
                    state = "ok" if ok else "error"
                    self.stdout.write(
                        f"Job {job.pk} message {job.message_id}: {state} "
                        f"({len(drafts)} drafts)"
                    )
                if options["once"]:
                    break
                if not results:
                    time.sleep(max(0.5, options["sleep"]))
        except KeyboardInterrupt:
            self.stdout.write(self.style.WARNING("Importer worker stopped."))
