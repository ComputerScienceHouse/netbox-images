from extras.scripts import *

from ipam.models.ip import IPAddress, Prefix
from netbox_kea import config_write, ip_parse, reservation_reads, subnet_catalogue
from netbox_kea.models import Server
from netbox_kea.reservation_edit import SetValue
from netbox_kea.reservations import (
    InSubnetReservationScope,
    IPv4Reservation,
    ReservationChange,
    ReservationIdentity,
)

from dcim.models import Interface
from utilities.exceptions import AbortScript

def get_prefix_and_dhcp_source(address):
  parent_prefixes = list(
    Prefix.objects.filter(
      prefix__net_contains_or_equals=address
    )
  )

  parent_prefixes.sort(key=lambda pre: pre.prefix.prefixlen)
  parent_prefixes.reverse()

  prefix_dhcp_source = None

  for prefix in parent_prefixes:
    if 'prefix_dhcp_source' not in prefix.custom_field_data:
        continue

    if prefix.custom_field_data['prefix_dhcp_source'] is not None:
      prefix_dhcp_source = prefix.custom_field_data['prefix_dhcp_source']
      break

  return parent_prefixes[0], prefix_dhcp_source

def create_kea_dhcpv4_reservation(address, mac, prefix):
  subnet = str(prefix)

  identity = ReservationIdentity("hw-address", mac)

  server = Server.objects.get(name="dhcp01-dsp")

  subnet_id = -1

  with subnet_catalogue.mutation(server, 4) as scope:
    subnet_result = scope.find_by_cidr(subnet)

    if subnet_result is None:
      raise AbortScript(f"IP Subnet {subnet} is not in kea's server's list")

    subnet_id = subnet_result.identity.subnet_id
  
  # None is subnet id
  current_reservation = reservation_reads.read_by_identity(server, 4, subnet_id, identity)
  

  if current_reservation:
    # edit
    def build_reservation_change(subnet, catalogue):
      return ReservationChange(
        addresses=SetValue((ip_parse.ip_address(address.split('/')[0]),)),
        # TODO: hostname=
      )

    outcome = config_write.edit_reservation(server, 4, subnet_id, identity, config_write.reservation_fingerprint(current_reservation), build_reservation_change)

    return outcome.application == 'applied', outcome
  else:
    # create new
    def build_reservation(subnet, catalogue):
      return IPv4Reservation(
        scope=InSubnetReservationScope(subnet.identity),
        identity=identity,
        addresses=(ip_parse.ip_address(address.split('/')[0]),),
        # TODO: hostname=
      )

    outcome = config_write.add_reservation(server, 4, subnet, build_reservation)

    return outcome.application == 'applied', outcome

def try_delete_kea_dhcpv4_reservation(address, mac, prefix):
  subnet = str(prefix)

  identity = ReservationIdentity("hw-address", mac)

  server = Server.objects.get(name="dhcp01-dsp")

  subnet_id = -1

  with subnet_catalogue.mutation(server, 4) as scope:
    subnet_result = scope.find_by_cidr(subnet)

    if subnet_result is None:
      return True, None

    subnet_id = subnet_result.identity.subnet_id
  
  # None is subnet id
  current_reservation = reservation_reads.read_by_identity(server, 4, subnet_id, identity)

  if current_reservation:
    outcome = config_write.delete_reservation(server, 4, subnet_id, identity)

    return outcome.application == 'applied', outcome

  return True, None

def handle_ip_dhcp_reservation(address, mac, dhcp_enabled, prefix = None, dhcp_source = None):
  if dhcp_source is None or prefix is None:
    prefix, dhcp_source = get_prefix_and_dhcp_source(address)

  match dhcp_source:
    case 'netbox':
      if not dhcp_enabled:
        return try_delete_kea_dhcpv4_reservation(address, mac, prefix)

      return create_kea_dhcpv4_reservation(address, mac, prefix)
    case 'bluecat':
      return False, 'bluecat needs to be implemented :)'
    case None:
      return True, 'no dhcp source for ip'

class UpdateIPDHCPScript(Script):
  class Meta(Script.Meta):
    name = "Update DHCP Reservation for IP"

  def run(self, data, commit):
    address = data['address']
    enable_dhcp = data['custom_fields']['ipaddress_dhcp_enable']
    interface_id = data['assigned_object_id']

    interface = Interface.objects.get(id=interface_id)
    mac = str(interface.mac_addresses.first())

    applied, outcome = handle_ip_dhcp_reservation(address, mac, enable_dhcp)

    if not applied:
      raise AbortScript(f"Could not apply reservation {outcome}")

class DeleteIPDHCPReservation(Script):
  class Meta(Script.Meta):
    name = "Delete DHCP Reservation for IP"

  def run(self, data, commit):
    address = data['address']
    enable_dhcp = data['custom_fields']['ipaddress_dhcp_enable']
    interface_id = data['assigned_object_id']

    interface = Interface.objects.get(id=interface_id)
    mac = str(interface.mac_addresses.first())

    if not enable_dhcp:
      return

    applied, outcome = handle_ip_dhcp_reservation(address, mac, False)

    if not applied:
      raise AbortScript(f"Could not apply reservation {outcome}")

class CreateAllDHCPReservations(Script):
  class Meta(Script.Meta):
    name = 'Update all DHCP Reservations'

  def run(self, data, commit):
    for ip in IPAddress.objects.all():
      address = str(ip.address)
      enable_dhcp = ip.custom_field_data['ipaddress_dhcp_enable']
      interface_id = ip.assigned_object_id

      try:
        interface = Interface.objects.get(id=interface_id)
        mac = str(interface.mac_addresses.first())

        prefix, dhcp_source = get_prefix_and_dhcp_source(address)

        applied, outcome = handle_ip_dhcp_reservation(address, mac, enable_dhcp, prefix, dhcp_source)

      except Exception as error:
        self.log_failure(f"could not create reservation for ip {address}, {ip}, {error}")
        continue

      self.log_info(f"updated or created reservation for ip {address}")

