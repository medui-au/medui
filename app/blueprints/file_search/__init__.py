from flask import Blueprint

bp = Blueprint('file_search', __name__)

from . import routes  # noqa: E402, F401
