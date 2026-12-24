"""Shared by the project-wide tests."""

from copy import deepcopy
from importlib import import_module
from pathlib import Path

import pytest
from django.apps import apps
from django.forms import BaseForm
from django.utils.module_loading import module_has_submodule


@pytest.fixture
def our_models():
    """Every model in our apps, without the link tables Django makes itself."""
    found = [
        model
        for model in apps.get_models()
        if model.__module__.startswith("apps.") and not model._meta.auto_created
    ]
    assert found, "No model found in apps/."
    return found


@pytest.fixture
def our_forms():
    """Every form in the forms.py of our apps. A form written anywhere else is not read."""
    modules = [
        import_module(f"{config.name}.forms")
        for config in apps.get_app_configs()
        if config.name.startswith("apps.") and module_has_submodule(config.module, "forms")
    ]
    if not modules:
        pytest.skip("No app has a forms.py yet.")
    found = [
        value
        for module in modules
        for value in vars(module).values()
        if isinstance(value, type)
        and issubclass(value, BaseForm)
        and value.__module__ == module.__name__
    ]
    assert found, "No form found in the forms.py of our apps."
    return found


@pytest.fixture
def sample_paper(settings):
    """Lets the site find the small paper of sample_paper.py: its templates, page and file."""
    settings.ROOT_URLCONF = "sample_paper"
    templates = deepcopy(settings.TEMPLATES)
    templates[0]["DIRS"].append(Path(__file__).with_name("templates"))
    settings.TEMPLATES = templates
