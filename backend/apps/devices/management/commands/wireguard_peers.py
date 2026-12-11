"""Print a server's WireGuard peers, for ``wg syncconf`` (run by a timer, SDD 12.5)."""

from django.core.management.base import BaseCommand

from apps.devices.services import wireguard_peers


class Command(BaseCommand):
    help = "Print [Peer] sections for every active router on one server's tunnel."

    def add_arguments(self, parser):
        parser.add_argument("--server", type=int, choices=[1, 2], required=True)

    def handle(self, *args, server, **options):
        self.stdout.write(wireguard_peers(server), ending="")
