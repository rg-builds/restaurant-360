from django.core.management.base import BaseCommand

from restaurants.models import Table


class Command(BaseCommand):
    help = "Regenerate every table QR code so it points at the current SITE_URL."

    def handle(self, *args, **options):
        count = 0
        for table in Table.objects.select_related("restaurant"):
            if table.qr_code:
                table.qr_code.delete(save=False)
            table.generate_qr()
            table.save()
            count += 1
        self.stdout.write(self.style.SUCCESS(f"Regenerated {count} table QR codes."))
