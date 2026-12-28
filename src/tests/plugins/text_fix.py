"""Preserve a link when correcting its visible wording."""

id = "text_fix"
api_version = 2


def generate_config(context):
    return b'[wording]\noriginal = "See chapter"\nreplacement = "See appendix"\n'


def compile(context):
    import tomllib

    plan = tomllib.loads(context.config.decode())["wording"]
    book = context.compile_generic()
    target = book.find(page=1, text=plan["original"])
    book.replace(target, plan["replacement"])
    return book
