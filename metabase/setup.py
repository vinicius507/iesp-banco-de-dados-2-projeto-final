"""Configura o Metabase pela API: admin, conexão, perguntas e dashboard.

Roda no serviço `metabase-setup` a cada `docker compose up`. É idempotente:
perguntas e dashboard são localizados pelo nome e atualizados.
"""

import json
import os
import sys
import time
import urllib.error
import urllib.request

from dashboard import CARDS, DASHBOARD_DESCRIPTION, DASHBOARD_NAME, TABS, YEARS

URL = os.environ["MB_URL"]
EMAIL = os.environ["MB_ADMIN_EMAIL"]
PASSWORD = os.environ["MB_ADMIN_PASSWORD"]
DB_NAME = "Biblioteca (DW)"
COLLECTION_NAME = "Biblioteca"
YEAR_PARAMETER = "ano"

session = None


def api(method, path, body=None):
    headers = {"Content-Type": "application/json"}
    if session:
        headers["X-Metabase-Session"] = session
    request = urllib.request.Request(
        URL + path,
        data=None if body is None else json.dumps(body).encode(),
        headers=headers,
        method=method,
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            content = response.read()
    except urllib.error.HTTPError as error:
        detail = error.read().decode(errors="replace")[:2000]
        raise RuntimeError(f"{method} {path} -> {error.code}: {detail}") from error
    return json.loads(content) if content else None


def log_in():
    global session
    properties = api("GET", "/api/session/properties")
    if not properties["has-user-setup"]:
        session = api("POST", "/api/setup", {
            "token": properties["setup-token"],
            "user": {
                "email": EMAIL,
                "password": PASSWORD,
                "first_name": "Admin",
                "last_name": "Biblioteca",
                "site_name": "Biblioteca",
            },
            "prefs": {
                "site_name": "Biblioteca",
                "site_locale": "pt_BR",
                "allow_tracking": False,
            },
        })["id"]
        return
    try:
        session = api("POST", "/api/session", {
            "username": EMAIL,
            "password": PASSWORD,
        })["id"]
    except RuntimeError as error:
        sys.exit(
            f"O Metabase já tem outro administrador e o login de {EMAIL} falhou.\n"
            "Informe MB_ADMIN_EMAIL/MB_ADMIN_PASSWORD desse usuário ou apague o "
            "volume do Metabase (veja o README).\n"
            f"{error}"
        )


def ensure_database():
    for database in api("GET", "/api/database")["data"]:
        if database["name"] == DB_NAME:
            return database["id"]
    return api("POST", "/api/database", {
        "name": DB_NAME,
        "engine": "postgres",
        "details": {
            "host": "db",
            "port": 5432,
            "dbname": os.environ["POSTGRES_DB"],
            "user": os.environ["POSTGRES_USER"],
            "password": os.environ["POSTGRES_PASSWORD"],
            "ssl": False,
            "schema-filters-type": "inclusion",
            "schema-filters-patterns": "dw",
        },
    })["id"]


def run_query(database_id, sql):
    result = api("POST", "/api/dataset", {
        "database": database_id,
        "type": "native",
        "native": {"query": sql},
    })
    if result["status"] != "completed":
        raise RuntimeError(result.get("error"))
    return result["data"]["rows"]


def wait_for_data(database_id):
    sql = "SELECT count(*) FROM dw.fato_emprestimos"
    for _ in range(30):
        try:
            if run_query(database_id, sql)[0][0] > 0:
                return
        except RuntimeError as error:
            print(error)
        time.sleep(2)
    sys.exit(
        "dw.fato_emprestimos não existe ou está vazia. Os scripts de src/ só "
        "rodam num volume novo do Postgres (veja o README)."
    )


def ensure_collection():
    for collection in api("GET", "/api/collection"):
        if collection["name"] == COLLECTION_NAME and not collection.get("archived"):
            return collection["id"]
    return api("POST", "/api/collection", {"name": COLLECTION_NAME})["id"]


def items_by_name(collection_id, model):
    items = api("GET", f"/api/collection/{collection_id}/items?models={model}")
    return {item["name"]: item["id"] for item in items["data"]}


def card_payload(card, database_id, collection_id):
    template_tags = {}
    if "{{ano}}" in card["sql"]:
        template_tags[YEAR_PARAMETER] = {
            "id": "ano-tag",
            "name": YEAR_PARAMETER,
            "display-name": "Ano",
            "type": "number",
        }
    return {
        "name": card["name"],
        "description": card.get("description"),
        "display": card["display"],
        "collection_id": collection_id,
        "visualization_settings": card.get("settings", {}),
        "dataset_query": {
            "database": database_id,
            "type": "native",
            "native": {"query": card["sql"], "template-tags": template_tags},
        },
    }


def save_cards(database_id, collection_id):
    existing = items_by_name(collection_id, "card")
    ids = {}
    for card in CARDS:
        payload = card_payload(card, database_id, collection_id)
        if card["name"] in existing:
            card_id = existing[card["name"]]
            api("PUT", f"/api/card/{card_id}", payload)
        else:
            card_id = api("POST", "/api/card", payload)["id"]

        result = api("POST", f"/api/card/{card_id}/query")
        if result["status"] != "completed":
            sys.exit(f"Consulta '{card['name']}' falhou: {result.get('error')}")
        print(f"{card['name']}: {result['row_count']} linhas")
        ids[card["name"]] = card_id
    return ids


def save_dashboard(collection_id, card_ids):
    existing = items_by_name(collection_id, "dashboard")
    dashboard_id = existing.get(DASHBOARD_NAME) or api("POST", "/api/dashboard", {
        "name": DASHBOARD_NAME,
        "collection_id": collection_id,
    })["id"]

    cards = {card["name"]: card for card in CARDS}
    tabs, dashcards = [], []
    for tab_number, (tab_name, layout) in enumerate(TABS, start=1):
        tab_id = -tab_number
        tabs.append({"id": tab_id, "name": tab_name})
        for item, column, row, width, height in layout:
            dashcard = {
                "id": -(len(dashcards) + 1),
                "dashboard_tab_id": tab_id,
                "col": column,
                "row": row,
                "size_x": width,
                "size_y": height,
                "parameter_mappings": [],
                "visualization_settings": {},
            }
            if item in cards:
                dashcard["card_id"] = card_ids[item]
                if "{{ano}}" in cards[item]["sql"]:
                    dashcard["parameter_mappings"] = [{
                        "parameter_id": YEAR_PARAMETER,
                        "card_id": card_ids[item],
                        "target": ["variable", ["template-tag", YEAR_PARAMETER]],
                    }]
            else:
                # Item que não é pergunta: texto explicativo.
                dashcard["card_id"] = None
                dashcard["visualization_settings"] = {
                    "virtual_card": {
                        "name": None,
                        "display": "text",
                        "visualization_settings": {},
                        "dataset_query": {},
                        "archived": False,
                    },
                    "text": item,
                }
            dashcards.append(dashcard)

    api("PUT", f"/api/dashboard/{dashboard_id}", {
        "description": DASHBOARD_DESCRIPTION,
        "width": "full",
        "parameters": [{
            "id": YEAR_PARAMETER,
            "name": "Ano",
            "slug": YEAR_PARAMETER,
            "type": "number/=",
            "sectionId": "number",
            "values_query_type": "list",
            "values_source_type": "static-list",
            "values_source_config": {"values": [str(year) for year in YEARS]},
        }],
        "tabs": tabs,
        "dashcards": dashcards,
    })
    return dashboard_id


def main():
    log_in()
    database_id = ensure_database()
    wait_for_data(database_id)
    collection_id = ensure_collection()
    card_ids = save_cards(database_id, collection_id)
    dashboard_id = save_dashboard(collection_id, card_ids)

    # Abre o dashboard direto após o login.
    api("PUT", "/api/setting/custom-homepage-dashboard", {"value": dashboard_id})
    api("PUT", "/api/setting/custom-homepage", {"value": True})

    print(f"Pronto: http://localhost:3000/dashboard/{dashboard_id}")
    print(f"Login: {EMAIL} (senha em MB_ADMIN_PASSWORD, veja o README)")


if __name__ == "__main__":
    main()
