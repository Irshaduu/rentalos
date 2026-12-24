"""Each business's records stay its own (docs/rules/businesses.md, ADR-0014).

Every business model builds on BusinessModel, every link to a business record
stays inside its business, and one leak test covers every business model by
itself. Every query is read by tests/test_queries.py.
"""

from importlib import import_module

import pytest
from django.contrib.auth.models import Group
from django.db import connection, models
from django.test.utils import isolate_apps

from apps.businesses.constraints import SameBranch, SameBusiness
from apps.businesses.models import (
    Branch,
    BranchModel,
    Business,
    BusinessModel,
    Godown,
    WrittenOnce,
)
from apps.businesses.tests.factories import BranchFactory, BusinessFactory
from apps.users.models import User

#: Models in our apps that do not belong to one business, and why (BUS-1).
NOT_BUSINESS_MODELS = {
    "users.User": "one person can belong to several businesses, each through a membership",
    "users.SignInCode": "a code belongs to its user, and is checked before anyone has a business",
    "businesses.Business": "it is the business itself",
}

#: Business models with no branch link, and why (BUS-2). A short list: each record of
#: any other model knows its branch, so a second branch changes no saved record.
BUSINESS_WIDE_MODELS = {
    "businesses.Branch": "it is the branch itself",
    "stock.Category": "every branch groups its items the same way",
    "stock.Item": "one item for the whole business: its pieces are counted per godown (STOCK-2)",
    "stock.ItemPhoto": "a photo of the item, which is one for the whole business",
    "customers.Customer": "one customer books in any branch, under one phone number (CUST-2)",
    "bookings.Venue": "a hall is the same place for every branch",
    "users.BusinessDetails": "the papers of every branch print one name and one address",
    "stock.PriceChange": "an item has one rent and one purchase price in the whole business",
    "stock.NameChange": "an item has one name in the whole business",
}

#: The only business records that may be deleted, and why. All others are kept, and marked.
DELETED_MODELS = {
    "stock.ItemPhoto": "a new photo takes the place of the old one (STOCK-23)",
}

#: The records that are never deleted while a record belongs to them (BUS-8).
KEPT_MODELS = (Business, Branch, Godown)


def business_problem(model):
    """What is wrong with a model's business link, or None when it is right."""
    if not issubclass(model, BusinessModel):
        return "it does not build on BusinessModel"
    pairs = [
        constraint
        for constraint in model._meta.constraints
        if isinstance(constraint, models.UniqueConstraint)
        and tuple(constraint.fields) == ("business", "id")
        and constraint.condition is None
    ]
    if not pairs:
        return "it lost the unique (business, id) pair: keep BusinessModel.Meta.constraints"
    return None


def branch_link_problem(model):
    """What is wrong with a business model's branch link, or None when it is right."""
    if issubclass(model, BranchModel) or model._meta.label in BUSINESS_WIDE_MODELS:
        return None
    return "it does not build on BranchModel, and it is not on the business-wide list"


def links(model):
    """Every link this model makes itself, not the ones Django adds for the other side."""
    return [
        field
        for field in model._meta.get_fields()
        if field.is_relation and not field.auto_created and field.related_model is not None
    ]


def unguarded_links(model):
    """Each link to a business record that PostgreSQL does not keep inside its business."""
    return links_without(SameBusiness, model, to=BusinessModel)


def links_out_of_the_branch(model):
    """Each link between two records of a branch that PostgreSQL does not keep inside it."""
    if not issubclass(model, BranchModel):
        return []
    return links_without(SameBranch, model, to=BranchModel)


def links_without(guard, model, *, to):
    """Each link to a record of this kind that does not carry this guard."""
    guarded = {
        constraint.link for constraint in model._meta.constraints if type(constraint) is guard
    }
    return [
        field.name
        for field in links(model)
        if issubclass(field.related_model, to) and field.name not in guarded
    ]


def unprotected_links(model):
    """Each link to a business, a branch or a godown that would let it be deleted."""
    return [
        field.name
        for field in links(model)
        if issubclass(field.related_model, KEPT_MODELS)
        and not (
            isinstance(field, models.ForeignKey) and field.remote_field.on_delete is models.PROTECT
        )
    ]


def links_that_would_change_it(model):
    """Each link that would delete or empty a row written once when the other record goes.
    Django does that by itself, past every check of the row's own (ADR-0024)."""
    return [
        field.name
        for field in links(model)
        if field.many_to_many or field.remote_field.on_delete is not models.PROTECT
    ]


def factory_for(model):
    """The model's factory: <Model>Factory in its app's tests/factories.py, or None."""
    module_name = f"{model._meta.app_config.name}.tests.factories"
    try:
        module = import_module(module_name)
    except ModuleNotFoundError as error:
        # Only a missing factories file (or its tests folder) means "no factory";
        # a bad import inside the file must still fail loudly.
        if not f"{module_name}.".startswith(f"{error.name}."):
            raise
        return None
    return getattr(module, f"{model.__name__}Factory", None)


def business_models(our_models):
    return [model for model in our_models if model._meta.label not in NOT_BUSINESS_MODELS]


def test_bus_1_every_business_model_belongs_to_a_business(our_models):
    problems = {model._meta.label: business_problem(model) for model in business_models(our_models)}

    assert {label: problem for label, problem in problems.items() if problem} == {}


def test_bus_1_every_model_left_out_still_exists(our_models):
    assert NOT_BUSINESS_MODELS.keys() - {model._meta.label for model in our_models} == set()


def test_bus_1_a_model_without_a_business_is_caught():
    assert business_problem(User) == "it does not build on BusinessModel"


def test_bus_1_a_model_that_lost_the_unique_pair_is_caught():
    class Planted(BusinessModel):
        class Meta:
            abstract = True
            app_label = "businesses"
            constraints = []

    assert business_problem(Planted).startswith("it lost the unique (business, id) pair")


def test_bus_2_every_business_model_has_a_branch_link_or_a_reason(our_models):
    problems = {
        model._meta.label: branch_link_problem(model) for model in business_models(our_models)
    }

    assert {label: problem for label, problem in problems.items() if problem} == {}


def test_bus_2_every_business_wide_model_exists_and_has_no_branch_link(our_models):
    business_wide = [model for model in our_models if model._meta.label in BUSINESS_WIDE_MODELS]

    assert {model._meta.label for model in business_wide} == BUSINESS_WIDE_MODELS.keys()
    assert [model for model in business_wide if issubclass(model, BranchModel)] == []


def test_bus_2_a_model_with_no_branch_link_and_no_reason_is_caught():
    class Planted(BusinessModel):
        class Meta:
            abstract = True
            app_label = "businesses"

    assert "business-wide list" in branch_link_problem(Planted)


def test_bus_4_every_link_to_a_business_record_stays_inside_its_business(our_models):
    found = {model._meta.label: unguarded_links(model) for model in business_models(our_models)}

    assert {label: names for label, names in found.items() if names} == {}


@isolate_apps("apps.businesses")
def test_bus_4_a_link_with_no_same_business_is_caught_and_one_with_it_passes():
    class Planted(BusinessModel):
        unguarded = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="+")
        guarded = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="+")
        also_unguarded = models.OneToOneField(Branch, on_delete=models.PROTECT, related_name="+")
        many = models.ManyToManyField(Branch, related_name="+")

        class Meta(BusinessModel.Meta):
            app_label = "businesses"
            constraints = [SameBusiness("guarded", name="guarded_same_business")]

    assert sorted(unguarded_links(Planted)) == ["also_unguarded", "many", "unguarded"]


def test_bus_4_every_link_between_two_records_of_a_branch_stays_inside_it(our_models):
    found = {model._meta.label: links_out_of_the_branch(model) for model in our_models}

    assert {label: names for label, names in found.items() if names} == {}


@isolate_apps("apps.businesses")
def test_bus_4_a_link_with_no_same_branch_is_caught_and_one_with_it_passes():
    class Planted(BranchModel):
        # Kept inside its business, and still free to leave the branch.
        unguarded = models.ForeignKey(Godown, on_delete=models.PROTECT, related_name="+")
        guarded = models.ForeignKey(Godown, on_delete=models.PROTECT, related_name="+")

        class Meta(BranchModel.Meta):
            app_label = "businesses"
            constraints = [
                SameBusiness("unguarded", name="unguarded_same_business"),
                SameBranch("guarded", name="guarded_same_branch"),
            ]

    assert links_out_of_the_branch(Planted) == ["unguarded"]
    # The guard of the branch never stands in for the guard of the business.
    assert unguarded_links(Planted) == ["branch", "guarded"]


def test_bus_8_every_link_to_a_business_branch_or_godown_protects_it(our_models):
    found = {model._meta.label: unprotected_links(model) for model in our_models}

    assert {label: names for label, names in found.items() if names} == {}


@isolate_apps("apps.businesses")
def test_bus_8_a_link_that_would_let_one_be_deleted_is_caught():
    class Planted(BusinessModel):
        kept = models.ForeignKey(Godown, on_delete=models.PROTECT, related_name="+")
        gone_with_it = models.ForeignKey(Godown, on_delete=models.CASCADE, related_name="+")
        emptied = models.ForeignKey(Branch, null=True, on_delete=models.SET_NULL, related_name="+")
        many = models.ManyToManyField(Godown, related_name="+")

        class Meta(BusinessModel.Meta):
            app_label = "businesses"

    assert sorted(unprotected_links(Planted)) == ["emptied", "gone_with_it", "many"]


def test_every_business_model_that_may_be_deleted_is_on_the_list(our_models):
    found = {model._meta.label for model in business_models(our_models) if model.can_be_deleted}

    assert found == DELETED_MODELS.keys()


@pytest.mark.django_db
def test_stock_5_and_cust_7_a_business_record_is_never_deleted_though_nothing_links_to_it(
    our_models,
):
    kept = [m for m in business_models(our_models) if m._meta.label not in DELETED_MODELS]
    # A floor, so a test that found no model cannot pass for clean.
    assert {"stock.Item", "customers.Customer"} <= {model._meta.label for model in kept}

    for model in kept:
        record = factory_for(model)()
        this_one = model.objects.filter(pk=record.pk)
        for delete in (record.delete, this_one.delete):
            with pytest.raises(TypeError, match="never deleted|written once"):
                delete()
        assert this_one.exists(), model._meta.label


def test_no_link_can_delete_or_empty_a_row_written_once(our_models):
    written_once = [model for model in our_models if issubclass(model, WrittenOnce)]
    found = {model._meta.label: links_that_would_change_it(model) for model in written_once}

    assert {label: names for label, names in found.items() if names} == {}


@isolate_apps("apps.businesses")
def test_a_link_that_would_delete_or_empty_a_row_written_once_is_caught():
    class Planted(WrittenOnce, BusinessModel):
        kept = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="+")
        gone_with_it = models.ForeignKey(Branch, on_delete=models.CASCADE, related_name="+")
        emptied = models.ForeignKey(Branch, null=True, on_delete=models.SET_NULL, related_name="+")
        many = models.ManyToManyField(Branch, related_name="+")

        class Meta(BusinessModel.Meta):
            app_label = "businesses"

    assert sorted(links_that_would_change_it(Planted)) == ["emptied", "gone_with_it", "many"]


def test_a_factory_is_found_by_its_name():
    assert factory_for(Branch) is BranchFactory
    # An app with no factories file: Django's own.
    assert factory_for(Group) is None


@pytest.mark.django_db
def test_bus_6_a_business_sees_only_its_own_records(our_models):
    ours, theirs = BusinessFactory(), BusinessFactory()
    leaks = {}

    for model in business_models(our_models):
        make = factory_for(model)
        if make is None:
            leaks[model._meta.label] = f"no {model.__name__}Factory in its app's tests/factories.py"
            continue
        own, other = make(business=ours), make(business=theirs)
        seen = set(model.objects.for_business(ours))
        if own not in seen or other in seen:
            leaks[model._meta.label] = "for_business() did not return only its own records"

    assert leaks == {}
    # A factory gives its linked records the same business, or PostgreSQL refuses here.
    connection.check_constraints()


@pytest.mark.django_db
def test_bus_6_a_branch_sees_only_its_own_records(our_models):
    ours = BusinessFactory(first_branch=None)
    here, there = BranchFactory(business=ours), BranchFactory(business=ours)
    branch_models = [model for model in our_models if issubclass(model, BranchModel)]
    # A floor, so a test that found no model cannot pass for clean.
    assert branch_models
    leaks = {}

    for model in branch_models:
        make = factory_for(model)
        if make is None:
            leaks[model._meta.label] = f"no {model.__name__}Factory in its app's tests/factories.py"
            continue
        own, other = make(business=ours, branch=here), make(business=ours, branch=there)
        seen = set(model.objects.for_business(ours).for_branch(here))
        if own not in seen or other in seen:
            leaks[model._meta.label] = "for_branch() did not return only its own records"

    assert leaks == {}
