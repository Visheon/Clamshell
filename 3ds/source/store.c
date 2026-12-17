#include "store.h"

#include <jansson.h>
#include <string.h>
#include <sys/stat.h>

static char token_copy[128];

// Read the whole file. Always returns an object (empty if the file is missing or broken).
static json_t *load(void)
{
    json_t *root = json_load_file(STORE_PATH, 0, NULL);
    if (!json_is_object(root)) {
        json_decref(root);           // json_decref(NULL) is allowed and does nothing
        root = json_object();
    }
    return root;
}

static bool save(json_t *root)
{
    mkdir("sdmc:/3ds", 0777);        // fails harmlessly if the folder exists
    mkdir(STORE_DIR, 0777);
    return json_dump_file(root, STORE_PATH, JSON_INDENT(2)) == 0;
}

const char *store_token_for(const char *pc_name)
{
    json_t *root = load();
    // json_object_get returns NULL when anything along the way is missing.
    json_t *pc = json_object_get(json_object_get(root, "pcs"), pc_name);
    const char *token = json_string_value(json_object_get(pc, "token"));

    const char *result = NULL;
    if (token && strlen(token) < sizeof token_copy) {
        strcpy(token_copy, token);   // copy it out before freeing the JSON
        result = token_copy;
    }
    json_decref(root);
    return result;
}

bool store_save_token(const char *pc_name, const char *token)
{
    json_t *root = load();
    json_t *pcs = json_object_get(root, "pcs");
    if (!json_is_object(pcs)) {
        pcs = json_object();
        json_object_set_new(root, "pcs", pcs);   // root now owns pcs
    }
    json_object_set_new(pcs, pc_name, json_pack("{s:s}", "token", token));
    bool ok = save(root);
    json_decref(root);
    return ok;
}

void store_forget(const char *pc_name)
{
    json_t *root = load();
    json_object_del(json_object_get(root, "pcs"), pc_name);
    save(root);
    json_decref(root);
}