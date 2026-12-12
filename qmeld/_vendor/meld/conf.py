# Written by maint/vendor.py in place of Meld's generated meld/conf.py.


def _(message: str) -> str:
    return message


def ngettext(singular: str, plural: str, n: int) -> str:
    return singular if n == 1 else plural
