from django.core.management.base import BaseCommand, CommandError

from apps.email.keys import issue_service_key


class Command(BaseCommand):
    help = 'Create a service API key. The plaintext key is printed once.'

    def add_arguments(self, parser):
        parser.add_argument('--service', required=True)
        parser.add_argument('--lanes', default='transactional')
        parser.add_argument('--prefixes', default='')
        parser.add_argument('--name', default='')
        parser.add_argument(
            '--allowed-company',
            action='append',
            type=int,
            default=[],
            metavar='ID',
            help='Company id this key may address. Repeat for several companies.',
        )
        parser.add_argument(
            '--all-companies',
            action='store_true',
            help='Let the key address every company. Required when --allowed-company is omitted.',
        )

    def handle(self, *args, **options):
        service = options['service'].strip()
        if not service:
            raise CommandError('service is required')
        companies = list(dict.fromkeys(options['allowed_company']))
        if companies and options['all_companies']:
            raise CommandError('use either --allowed-company or --all-companies, not both')
        if not companies and not options['all_companies']:
            raise CommandError('pass --allowed-company <id> to scope the key, or --all-companies to allow every company')
        if any(company_id < 1 for company_id in companies):
            raise CommandError('--allowed-company must be a positive integer')
        prefixes = [item.strip() for item in options['prefixes'].split(',') if item.strip()]
        if not prefixes:
            prefixes = [f'{service}.']
        lanes = [item.strip() for item in options['lanes'].split(',') if item.strip()]
        raw, client = issue_service_key(
            service=service,
            name=options['name'] or service,
            allowed_lanes=lanes,
            allowed_template_prefixes=prefixes,
            allowed_company_ids=companies or None,
        )
        self.stdout.write(f'id={client.pk}')
        self.stdout.write(f'prefix={client.key_prefix}')
        if not companies:
            self.stderr.write(self.style.WARNING('Warning: this key can address every company.'))
        self.stdout.write(raw)
