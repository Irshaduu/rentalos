"""Makes one estimate in the made-up business, for a customer with a name in Malayalam, and prints
the address of its paper. try_image.py runs it inside the image, through "manage.py shell"."""

import uuid
from datetime import timedelta

from django.urls import reverse
from django.utils import timezone

from apps.bookings.management.commands.demo import DEMO
from apps.bookings.services import add_venue, make_estimate
from apps.bookings.times import usual_times
from apps.businesses.models import Branch, Business
from apps.customers.models import Kind
from apps.customers.services import add_customer
from apps.stock.models import Item
from apps.users.models import Role
from apps.users.selectors import people_of

business = Business.objects.get(pk=DEMO)
branch = Branch.objects.for_business(business).get()
by = people_of(business).get(role=Role.OFFICE_STAFF).user
customer, _made = add_customer(business, uuid.uuid7(), name="മഴവിൽ ഇവന്റ്സ്", kind=Kind.COMPANY)
venue, _made = add_venue(business, uuid.uuid7(), name="Sample Hall", town="Sample Town")
day = timezone.localdate() + timedelta(days=10)
times = usual_times(day, day, timezone.now())
estimate, _made = make_estimate(
    business,
    branch,
    uuid.uuid7(),
    by,
    customer=customer,
    pieces={item.pk: 1 for item in Item.objects.for_business(business)},
    event="Wedding",
    venue=venue,
    first_day=day,
    last_day=day,
    loading_at=times.loading_at,
    setup_at=times.setup_at,
    back_at=times.back_at,
)
print(reverse("bookings:estimate_file", args=[estimate.pk]))
