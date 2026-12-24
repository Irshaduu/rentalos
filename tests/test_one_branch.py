"""Nobody sees a branch or a godown until a second one exists (BUS-9, docs/rules/businesses.md).

Like the permission matrix, this test finds every page by itself.
"""

import pytest
from test_permissions import ACCOUNTANT, GODOWN, MATRIX, OFFICE, OWNER, address_of, sign_in_as
from test_query_counts import FEW, WITH_ROWS

from apps.businesses.models import Branch
from apps.businesses.tests.factories import GodownFactory
from apps.users.models import Membership

#: Names that no page says for another reason.
BRANCH, GODOWN_NAME = "Quaggabranch", "Quaggagodown"


@pytest.mark.django_db
@pytest.mark.parametrize("visitor", [OWNER, ACCOUNTANT, OFFICE, GODOWN])
def test_bus_9_no_page_names_the_one_branch_or_its_one_godown(client, visitor):
    business = sign_in_as(client, visitor)
    member = Membership.objects.for_business(business).get()
    Branch.objects.for_business(business).filter(pk=member.branch_id).update(name=BRANCH)
    GodownFactory(branch=member.branch, name=GODOWN_NAME)
    opened = [name for name in sorted(MATRIX) if MATRIX[name][visitor] == 200]
    # A floor, so a walk that opened nothing cannot pass for clean.
    assert "stock:stock" in opened

    said = {}
    for name in opened:
        address = address_of(name, business)
        if name in WITH_ROWS:
            address, add_row = WITH_ROWS[name](member)
            for _ in range(FEW):
                add_row()
        page = client.get(address)
        assert page.status_code == 200, address
        said[name] = [word for word in (BRANCH, GODOWN_NAME) if word.encode() in page.content]

    assert {name: words for name, words in said.items() if words} == {}
