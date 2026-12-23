def first_message(job, lead):
    price = ""
    if job["max_price"]:
        price=f" Бюджет — до {job['max_price']:g} {job['currency']}."
    return (
        f"Здравствуйте! Интересует {job['query']}.{price} "
        f"Подскажите, пожалуйста, товар сейчас в наличии, какая окончательная цена "
        f"и возможна ли доставка? Если всё подходит, рассматриваю оплату {job['payment']}."
    )
