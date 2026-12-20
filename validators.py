from extras.validators import CustomValidator

class DNSValidator(CustomValidator):
    def validate(self, instance, request):
        from netbox_dns.models import Record
        from netbox_dns.choices import RecordTypeChoices
        from django.contrib import messages

        messages.info(request, instance)

        otherRecords = Record.objects.filter(name=instance.name, zone=instance.zone)

        # Exclude the same instance from these queries, we have to do this so that SOA stuff works
        if instance.pk:
            otherRecords = otherRecords.exclude(pk=instance.pk)

        if instance.type == RecordTypeChoices.AAAA:
            records = otherRecords.filter(type=RecordTypeChoices.A)
            if records.exists() and records[0].ipam_ip_address.assigned_object_id != instance.ipam_ip_address.assigned_object_id:
                self.fail("iPv4 Record for this name exists on a different interface!", field='name')
            records = otherRecords.filter(type=RecordTypeChoices.CNAME)
            if records.exists():
                self.fail("Record for this name in this zone already exists!", field='name')

        if instance.type == RecordTypeChoices.A:
            records = otherRecords.filter(type=RecordTypeChoices.AAAA)
            if records.exists() and records[0].ipam_ip_address.assigned_object_id != instance.ipam_ip_address.assigned_object_id:
                self.fail("iPv6 Record for this name exists on a different interface!", field='name')
            records = otherRecords.filter(type=RecordTypeChoices.CNAME)
            if records.exists():
                self.fail("Record for this name in this zone already exists!", field='name')

        if instance.type == RecordTypeChoices.CNAME:
            records = otherRecords.filter(type__in=[RecordTypeChoices.A, RecordTypeChoices.AAAA])
            if records.exists():
                self.fail("Record for this name in this zone already exists!", field='name')

        records = otherRecords.filter(type=instance.type)

        messages.info(request, records)

        if records.exists():
            self.fail("Record of given type for this name in this zone already exists!", field='name')

class IPAddressValidator(CustomValidator):
    def validate(self, instance, request):
        from ipam.models.ip import Prefix

        if (instance.address == ''):
            return

        if instance.custom_field_data['ipaddress_dhcp_enable']:
            # IPv6 moment
            if instance.address.version == 6:
                self.fail("DHCP for ipv6 is not currently supported")
                return

            # This is here so that this will work once dhcp for v6 is set up
            mask_size = 32 if instance.address.version == 4 else 128

            net = f"{instance.address.ip}/{mask_size}"

            parent_prefixes = list(
                Prefix.objects.filter(
                    prefix__net_contains=net,
                    vrf=instance.vrf
                )
            )

            parent_prefixes.sort(key=lambda pre: pre.prefix.prefixlen)

            for prefix in parent_prefixes:
                if 'prefix_dhcp_source' not in prefix.custom_field_data:
                    continue

                if prefix.custom_field_data['prefix_dhcp_source'] is not None:
                    return

            self.fail("DHCP IP is not in a dhcp-enabled prefix")

