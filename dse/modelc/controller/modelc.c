// Copyright 2023 Robert Bosch GmbH
//
// SPDX-License-Identifier: Apache-2.0

#include <stdlib.h>
#include <stdio.h>
#include <stdint.h>
#include <assert.h>
#include <errno.h>
#include <unistd.h>
#include <string.h>
#include <dlfcn.h>
#include <dse/testing.h>
#include <dse/logger.h>
#include <dse/platform.h>
#include <dse/clib/collections/hashmap.h>
#include <dse/clib/collections/vector.h>
#include <dse/clib/util/cleanup.h>
#include <dse/clib/util/strings.h>
#include <dse/clib/util/yaml.h>
#include <dse/modelc/adapter/transport/endpoint.h>
#include <dse/modelc/controller/controller.h>
#include <dse/modelc/controller/model_private.h>
#include <dse/modelc/model/lua.h>
#include <dse/modelc/schema.h>
#include <dse/ncodec/codec.h>
#include <dse/pdunet/pdunet.h>
#include <dse/modelc/model.h>


#define UNUSED(x)         ((void)x)
#define ARRAY_SIZE(x)     (sizeof(x) / sizeof(x[0]))
#define VIRTUAL_MODEL_UID 9000009

/* CLI related defaults. */
#define MODEL_TIMEOUT     60


static double __stop_request = 0; /* Very private, indicate stop request. */

extern ModelSignalIndex __model_index__(
    ModelDesc* m, const char* vname, const char* sname);


/* pdunet.c */
extern PduNetwork* model_pdunet_setup(SimulationSpec* sim,
    ModelInstanceSpec* mi, void* ncodec, SchemaLabel* net_labels,
    SchemaLabel* sg_labels);
extern PduNetwork* pdunet_find(ModelInstanceSpec* mi, void* ncodec);


static int _destroy_model_function(void* item, void* additional_data)
{
    UNUSED(additional_data);

    ModelFunctionIndexItem* mf_item = item;
    model_function_destroy(mf_item->mf);
    return 0;
}


static void _destroy_model_instances(SimulationSpec* sim)
{
    ModelInstanceSpec* _instptr = sim->instance_list;
    while (_instptr && _instptr->name) {
        ModelInstancePrivate* mip = _instptr->private;

        /* Lua Runtime. */
        if (mip && mip->lua_state != NULL) {
            lua_model_destroy(mip->lua_state);
            mip->lua_state = NULL;
        }

        /* PDU Net. */
        for (size_t i = 0; i < vector_len(&mip->pdunet); i++) {
            PduNetwork* net = NULL;
            vector_at(&mip->pdunet, i, &net);
            if (net) pdunet_destroy(net);
        }
        vector_reset(&mip->pdunet);

        /* Model Desc and Signal Vectors. */
        free(_instptr->name);
        free(_instptr->model_definition.full_path);
        if (_instptr->model_desc) {
            if (_instptr->model_desc->sv)
                model_sv_destroy(_instptr->model_desc->sv);
            free(_instptr->model_desc);
        }

        /* ControllerModel */
        ControllerModel* cm = mip->controller_model;
        if (cm) {
            vector_foreach(&cm->model_functions, _destroy_model_function, NULL);
            vector_reset(&cm->model_functions);
            if (cm->handle) dlclose(cm->handle);
            free(cm);
            cm = NULL;
        }

        /* Adapter Model. */
        AdapterModel* am = mip->adapter_model;
        if (am) {
            adapter_destroy_adapter_model(am);
            am = NULL;
        }


        /* Private data. */
        free(mip);

        /* Next instance? */
        _instptr++;
    }
    free(sim->instance_list);
}

static char* _dse_path_cat(const char* a, const char* b)
{
    if (a == NULL && b == NULL) return NULL;

    /* Caller will free. */
    int len = 2;  // '/' + NULL.
    len += (a) ? strlen(a) : 0;
    len += (b) ? strlen(b) : 0;
    char* path = calloc(len, sizeof(char));

    if (a && b) {
        snprintf(path, len, "%s/%s", a, b);
    } else {
        strncpy(path, a ? a : b, len - 1);
    }

    return path;
}

static int _configure_mcl(ModelInstanceSpec* mi)
{
    ModelInstancePrivate* mip = mi->private;

    mip->mcl_name = dse_yaml_get_scalar(mi->spec, MI_RUNTIME_MCL_PATH);
    assert(mip->mcl_name);
    log_notice("Model Instance:");
    log_notice("  Name: %s", mi->name);
    log_notice("  UID: %u", mi->uid);
    log_notice("  MCL Name: %s", mip->mcl_name);

    if (strcmp(mip->mcl_name, MI_RUNTIME_LUA_MCL_NAME) == 0) {
        mip->mcl_create_func = lua_mcl_create;
        mip->mcl_destroy_func = lua_mcl_destroy;
        return 0;
    } else {
        log_error("MCL runtime not available!");
        return EINVAL;
    }
}

int modelc_configure_model(ModelCArguments* args, ModelInstanceSpec* mi)
{
    assert(args);
    assert(mi);
    errno = 0;

    YamlNode*   mi_node;
    YamlNode*   md_doc;
    YamlNode*   node;
    const char* model_name = NULL;

    /* Set a reference to the parsed YAML Doc List.  */
    mi->yaml_doc_list = args->yaml_doc_list;

    /* Model Instance: locate in stack. */
    mi_node = dse_yaml_find_node_in_seq_in_doclist(
        args->yaml_doc_list, "Stack", "spec/models", "name", mi->name);
    if (mi_node == NULL) {
        if (errno == 0) errno = EINVAL;
        log_error("Model Instance (%s) not found in Stack!", mi->name);
        return errno;
    }
    mi->spec = mi_node;
    /* UID, if not set (0) will be assigned by SimBus. */
    if (mi->uid == 0) {
        node = dse_yaml_find_node(mi_node, "uid");
        if (node) mi->uid = strtoul(node->scalar, NULL, 10);
    }

    /* Check if this Model Instance uses a built-in MCL. */
    if (dse_yaml_find_node(mi_node, MI_RUNTIME_MCL_PATH) != NULL) {
        return _configure_mcl(mi);
    }

    /* Name. */
    node = dse_yaml_find_node(mi_node, "model/name");
    if (node && node->scalar) {
        model_name = node->scalar;
    } else {
        if (errno == 0) errno = EINVAL;
        log_error("Model Definition not found!");
        return errno;
    }
    mi->model_definition.name = model_name;
    /* Path. */
    node = dse_yaml_find_node(mi_node, "model/metadata/annotations/path");
    if (node && node->scalar) {
        mi->model_definition.path = node->scalar;
        /* Load and add the Model Definition to the doc list. */
        char* md_file = _dse_path_cat(mi->model_definition.path, "model.yaml");
        log_notice("Load YAML File: %s", md_file);
        args->yaml_doc_list =
            dse_yaml_load_file(NULL, md_file, args->yaml_doc_list);
        free(md_file);
    }
    /* Model Definition. */
    const char* selector[] = { "metadata/name" };
    const char* value[] = { model_name };
    md_doc = dse_yaml_find_doc_in_doclist(
        args->yaml_doc_list, "Model", selector, value, 1);
    if (md_doc) {
        mi->model_definition.doc = md_doc;
        /* Filename (of the dynlib) */
        const char* selectors[] = { "os", "arch" };
        const char* values[] = { PLATFORM_OS, PLATFORM_ARCH };
        YamlNode*   dl_node;

        dl_node = dse_yaml_find_node_in_seq(
            md_doc, "spec/runtime/dynlib", selectors, values, 2);
        if (dl_node) {
            node = dse_yaml_find_node(dl_node, "path");
            if (node && node->scalar) {
                mi->model_definition.file = node->scalar;
            } else {
                log_fatal("Model path not found in Model Definition!");
            }
        }
    }

    /* CLI overrides, development use case (normally take from stack). */
    if (args->file) mi->model_definition.file = args->file;
    if (args->path) mi->model_definition.path = args->path;

    /* Final adjustments. */
    if (mi->model_definition.file) {
        mi->model_definition.full_path =
            _dse_path_cat(mi->model_definition.path, mi->model_definition.file);
    }


    log_notice("Model Instance:");
    log_notice("  Name: %s", mi->name);
    log_notice("  UID: %u", mi->uid);
    log_notice("  Model Name: %s", mi->model_definition.name);
    log_notice("  Model Path: %s", mi->model_definition.path);
    log_notice("  Model File: %s", mi->model_definition.file);
    log_notice("  Model Location: %s", mi->model_definition.full_path);

    return 0;
}


static void _allocate_mi_objects(ModelInstanceSpec* inst, const char* name)
{
    inst->private = calloc(1, sizeof(ModelInstancePrivate));
    assert(inst->private);
    inst->name = strdup(name);
    ModelInstancePrivate* mip = inst->private;

    /* Allocate a Controller Model object. */
    mip->controller_model = calloc(1, sizeof(ControllerModel));
    mip->controller_model->model_functions = vector_make(
        sizeof(ModelFunctionIndexItem), 0, controller_name2mf_compar);
    /* Allocate a Adapter Model object. */
    mip->adapter_model = calloc(1, sizeof(AdapterModel));
    mip->adapter_model->channels =
        vector_make(sizeof(ChannelIndexItem), 0, adapter_name2ch_compar);
    /* Allocate PDU Net vector. */
    mip->pdunet = vector_make(sizeof(PduNetwork*), 4, NULL);
}


#define MODEL_NAME_SEP ";,"

int modelc_configure(ModelCArguments* args, SimulationSpec* sim)
{
    assert(args);
    assert(sim);
    errno = 0;

    int model_count = 0;
    {
        char* model_names = strdup(args->name);
        char* _saveptr = NULL;
        char* _nameptr = strtok_r(model_names, MODEL_NAME_SEP, &_saveptr);
        while (_nameptr) {
            model_count++;
            _nameptr = strtok_r(NULL, MODEL_NAME_SEP, &_saveptr);
        }
        free(model_names);
    }
    log_trace("Parsed %d model names from %s", model_count, args->name);
    if (model_count == 0) {
        log_error("No model names parsed from arg (or stack): %s", args->name);
        errno = EINVAL;
        return -1;
    }
    sim->instance_list = calloc(model_count + 1, sizeof(ModelInstanceSpec));

    /* Configure the Simulation spec. */
    sim->transport = args->transport;
    sim->uri = args->uri;
    sim->uid = args->uid;
    sim->timeout = args->timeout;
    sim->step_size = args->step_size;
    sim->end_time = args->end_time;
    sim->sim_path = args->sim_path;
    sim->spec = modelc_find_stack(args);
    dse_yaml_get_bool(
        sim->spec, "spec/runtime/sequential", &sim->sequential_cosim);

    log_notice("Simulation Parameters:");
    log_notice("  Step Size: %f", sim->step_size);
    log_notice("  End Time: %f", sim->end_time);
    log_notice("  Model Timeout: %f", sim->timeout);
    log_notice("  Sim Path: %s", sim->sim_path);
    log_notice("  Stacked: %s", model_count > 1 ? "yes" : "no");
    log_notice("  Sequential: %s", sim->sequential_cosim ? "yes" : "no");

    log_notice("Transport:");
    log_notice("  Transport: %s", sim->transport);
    log_notice("  URI: %s", sim->uri);

    log_notice("Platform:");
    log_notice("  Platform OS: %s", PLATFORM_OS);
    log_notice("  Platform Arch: %s", PLATFORM_ARCH);

    /* Sanity-check any configuration. */
    if (sim->timeout <= 0) sim->timeout = MODEL_TIMEOUT;
    if (sim->step_size > sim->end_time) {
        log_fatal("Step Size is greater than End Time!");
    }

    /* Load custom NCodec library. */
    const char* ncodec_lib_path = NULL;
    dse_yaml_get_string(
        sim->spec, "spec/runtime/ncodec/lib_path", &ncodec_lib_path);
    if (ncodec_lib_path != NULL) {
        if (ncodec_load(ncodec_lib_path, NULL) == 0) {
            log_notice("NCodec:");
            log_notice("  Lib: %s", ncodec_lib_path);
        } else {
            log_error("Unable to load configured NCodec Lib (path=%s)",
                ncodec_lib_path);
        }
    }

    /* Configure the Instance objects. */
    ModelInstanceSpec* _instptr = sim->instance_list;
    {
        char* model_names = strdup(args->name);
        char* _saveptr = NULL;
        char* _nameptr = strtok_r(model_names, MODEL_NAME_SEP, &_saveptr);
        while (_nameptr) {
            _allocate_mi_objects(_instptr, _nameptr);
            modelc_configure_model(args, _instptr);

            /* Next instance? */
            _nameptr = strtok_r(NULL, MODEL_NAME_SEP, &_saveptr);
            _instptr++;
        }
        free(model_names);
    }

    return 0;
}


int modelc_virtual_model(SimulationSpec* sim, const char* name)
{
    if (sim == NULL) return -EINVAL;
    if (name == NULL) return EINVAL; /* Not an error condition. */

    /* Reallocate the instance_list. */
    int                model_count = 0;
    ModelInstanceSpec* _instptr = sim->instance_list;
    while (_instptr && _instptr->name) {
        model_count++;
        _instptr++;
    }
    sim->instance_list = realloc(
        sim->instance_list, (model_count + 2) * sizeof(ModelInstanceSpec));
    memset(sim->instance_list + model_count, 0, 2 * sizeof(ModelInstanceSpec));
    _instptr = sim->instance_list + model_count; /* Now the new entry. */

    /* Allocate associated objects. */
    _allocate_mi_objects(_instptr, name);
    _instptr->yaml_doc_list = sim->instance_list->yaml_doc_list;
    _instptr->spec = NULL;
    _instptr->uid = VIRTUAL_MODEL_UID;
    _instptr->virtual_model = true;

    log_notice("Model Instance:");
    log_notice("  Name: %s", _instptr->name);
    log_notice("  UID: %u", _instptr->uid);

    return 0;
}


static int _configure_virtual_model_channel(
    ModelInstanceSpec* mi, SchemaObject* o)
{
    const char* alias = NULL;
    if (dse_yaml_get_string(o->doc, "metadata/name", &alias)) {
        log_error("Virtual Model SignalGroup metadata missing: metadata/name");
        return 0;
    }
    const char* name = NULL;
    if (dse_yaml_get_string(o->doc,
            "metadata/labels/" MODEL_RUNTIME_VIRTUAL_CHANNEL_NAME_LABEL,
            &name)) {
        log_error("Virtual Model SignalGroup metadata missing: "
                  "metadata/labels/" MODEL_RUNTIME_VIRTUAL_CHANNEL_NAME_LABEL);
        return 0;
    }

    /* Configure the channel. */
    int rc = model_configure_channel(mi, alias, MODEL_STEP_FUNC_NAME, name);
    if (rc != 0) {
        if (errno == 0) errno = rc;
        log_error("Channel could not be configured!.");
        return -EINVAL;
    }

    return 0;
}


static int _configure_virtual_model_channels(ModelInstanceSpec* mi)
{
    SchemaLabel vm_labels[] = {
        { .name = MODEL_RUNTIME_VIRTUAL_MODEL_NAME_LABEL, .value = mi->name },
    };
    SchemaObjectSelector vm_sel = {
        .kind = "SignalGroup",
        .labels = vm_labels,
        .labels_len = ARRAY_SIZE(vm_labels),
        .data = mi,
    };
    return schema_object_search(mi, &vm_sel, _configure_virtual_model_channel);
}


static int _configure_model_channel(YamlNode* ch_node, ModelInstanceSpec* mi)
{
    const char* name;

    /* Locate the channel by alias name. */
    dse_yaml_get_string(ch_node, "alias", &name);
    if (name == NULL) {
        /* Fallback to name. */
        dse_yaml_get_string(ch_node, "name", &name);
        if (name == NULL) {
            errno = EINVAL;
            log_error("Could not find channel alias or name!");
            return -EINVAL;
        }
    }

    /* Configure the channel. */
    int rc = model_configure_channel(mi, name, MODEL_STEP_FUNC_NAME, NULL);
    if (rc != 0) {
        if (errno == 0) errno = rc;
        log_error("Channel could not be configured! Check stack alias.");
        return -EINVAL;
    }

    return 0;
}


static int _model_function_register(
    ModelInstanceSpec* mi, const char* name, double step_size)
{
    int rc;
    errno = 0;

    /* Create the Model Function object. */
    ModelFunction* mf = calloc(1, sizeof(ModelFunction));
    if (mf == NULL) {
        log_error("ModelFunction malloc failed!");
        goto error_clean_up;
    }
    mf->name = name;
    mf->step_size = step_size;
    mf->channels = vector_make(
        sizeof(ModelFunctionChannelIndexItem), 0, controller_name2mfc_compar);
    /* Register the object with the Controller. */
    rc = controller_register_model_function(mi, mf);
    if (rc && (errno != EEXIST)) goto error_clean_up;
    return 0;

error_clean_up:
    model_function_destroy(mf);
    return errno;
}

int modelc_model_create(
    SimulationSpec* sim, ModelInstanceSpec* mi, ModelVTable* model_vtable)
{
    ModelInstancePrivate* mip = mi->private;

    /* Create the Model Function (to represent model_step). */
    if (model_vtable->step == NULL) {
        errno = EINVAL;
        log_error("Model has no " MODEL_STEP_FUNC_NAME "() function");
        return -errno;
    }
    int rc = _model_function_register(mi, MODEL_STEP_FUNC_NAME, sim->step_size);
    if (rc != 0) {
        if (errno == 0) errno = rc;
        log_error("Model function registration failed!");
        return rc;
    }

    /* Setup the channels and signal vector. */
    if (mi->virtual_model == true) {
        int rc = _configure_virtual_model_channels(mi);
        if (rc) {
            log_error("Model channel config failed (name=%s, rc=%d, errno=%d)",
                mi->name, rc, errno);
            if (errno == 0) errno = EINVAL;
            return -errno;
        }
    } else {
        YamlNode* c_node;
        if (dse_yaml_find_node(
                mi->model_definition.doc, "spec/runtime/gateway")) {
            log_debug("Select channels based on Model Instance (Gateway)");
            c_node = dse_yaml_find_node(mi->spec, "channels");
        } else if (mip && mip->mcl_create_func) {
            log_debug("Select channels based on Model Instance (MCL)");
            c_node = dse_yaml_find_node(mi->spec, "channels");
        } else {
            log_debug("Select channels based on Model Definition");
            c_node =
                dse_yaml_find_node(mi->model_definition.doc, "spec/channels");
        }
        if (c_node) {
            for (uint32_t i = 0; i < hashlist_length(&c_node->sequence); i++) {
                YamlNode* ch_node = hashlist_at(&c_node->sequence, i);
                int       rc = _configure_model_channel(ch_node, mi);
                if (rc) {
                    if (errno == 0) errno = EINVAL;
                    log_error(
                        "Model has no " MODEL_STEP_FUNC_NAME "() function");
                    return -errno;
                }
            }
        }
    }
    SignalVector* sv = model_sv_create(mi, sim);

    /* Setup the initial ModelDesc object. */
    ModelDesc* model_desc = calloc(1, sizeof(ModelDesc));
    memcpy(&model_desc->vtable, model_vtable, sizeof(ModelVTable));
    model_desc->index = model_desc->vtable.index = __model_index__;
    model_desc->sim = sim;
    model_desc->mi = mi;
    model_desc->sv = sv;
    mi->model_desc = model_desc; /* May be modified later, finalise. */

    /* Install the Lua Runtime. */
    // TODO: Decide if Lua MCL (i.e. modellib should be installed). If so
    // allocate the correct object (see lua_mcl_create()).
    mip->lua_state = lua_model_create(mip->lua_state, NULL);
    assert(mip->lua_state);

    /* Create PDU Network objects (if configuration is available). */
    for (SignalVector* sv_p = sv; sv_p->name; sv_p++) {
        if (sv_p->is_binary == false) continue;
        for (uint32_t i = 0; i < sv_p->count; i++) {
            /* NCodec */
            void* ncodec = sv_p->ncodec[i];
            if (ncodec == NULL) continue;

            /* PDU Net annotation */
            const char* pdunet_name =
                signal_annotation(sv_p, i, "pdunet", NULL);
            if (pdunet_name) {
                /* Network labels. */
                SchemaLabel net_labels[] = {
                    { .name = "signal", .value = sv_p->signal[i] },
                    { .name = "pdunet", .value = pdunet_name },
                    {},
                };
                /* SignalGroup Labels. */
                CLEANUP_P(void, sg_labels) = NULL;
                const char* channel_name =
                    signal_annotation(sv_p, i, "channel", NULL);
                if (channel_name) {
                    SchemaLabel labels[] = {
                        { .name = "model", .value = mi->name },
                        { .name = "channel", .value = channel_name },
                        {},
                    };
                    sg_labels = malloc(sizeof(labels));
                    memcpy(sg_labels, labels, sizeof(labels));
                }
                /* Create the PDU Network. */
                PduNetwork* net =
                    model_pdunet_setup(sim, mi, ncodec, net_labels, sg_labels);
                if (net) {
                    vector_push(&mip->pdunet, &net);
                }
            }
        }
    }

    /* Call create (if it exists). */
    if (model_desc->vtable.create) {
        errno = 0;
        ModelDesc* extended_model_desc = model_desc->vtable.create(model_desc);
        if (errno) {
            log_error("Error condition while calling " MODEL_CREATE_FUNC_NAME);
        }
        if (extended_model_desc) {
            if (extended_model_desc != model_desc) {
                /* The model returned an extended (new) ModelDesc object. */
                free(model_desc);
                model_desc = extended_model_desc;
            }
        }
        /* Reset some elements of the ModelDesc (don't trust the model). */
        model_desc->sim = sim;
        model_desc->mi = mi;
        model_desc->sv = sv;
    }

    /* PDU Net - Set initial condition to prevent Tx of entire network state
    on first step. */
    for (size_t i = 0; i < vector_len(&mip->pdunet); i++) {
        PduNetwork* net = NULL;
        vector_at(&mip->pdunet, i, &net);
        if (net) {
            pdunet_visit(net, NULL, pdunet_visit_set_checksum, NULL);
            pdunet_visit(net, NULL, pdunet_visit_clear_tx_flag, NULL);
        }
    }

    /* Finalise the ModelDesc object. */
    mi->model_desc = model_desc;
    return 0;
}


/**
 *  modelc_get_model_instance
 *
 *  Find the ModelInstanceSpec object representing the model instance with the
 *  given name in the referenced SimulationSpec* object.
 *
 *  Parameters
 *  ----------
 *  sim : SimulationSpec (pointer to)
 *      Simulation specification (contains all Model Instance objects).
 *  name : const char*
 *      Name of the requested model instance.
 *
 *  Returns
 *  -------
 *      ModelInstanceSpec (pointer to) : First model instance, whose property
 *  `name` is equal to the parameter `name`. NULL : No matching
 * ModelInstanceSpec object found.
 */
ModelInstanceSpec* modelc_get_model_instance(
    SimulationSpec* sim, const char* name)
{
    ModelInstanceSpec* _instptr = sim->instance_list;
    while (_instptr && _instptr->name) {
        if (strcmp(_instptr->name, name) == 0) return _instptr;
        /* Next instance. */
        _instptr++;
    }
    return NULL;
}


static Endpoint* _create_endpoint(SimulationSpec* sim)
{
    int       retry_count = 60;
    Endpoint* endpoint = NULL;

    /* Determine an alternate UID, if required. */
    uint32_t alt_uid = 0;
    for (ModelInstanceSpec* _instptr = sim->instance_list;
        _instptr && _instptr->name; _instptr++) {
        if (_instptr->uid) {
            alt_uid = _instptr->uid;
            break;
        }
    }

    while (--retry_count) {
        endpoint = endpoint_create(
            sim->transport, sim->uri, sim->uid, false, sim->timeout, alt_uid);
        if (endpoint) break;
        if (__stop_request) {
            /* Early stop request, only would occur if endpoint creation
               was failing due to misconfiguration. */
            errno = ECANCELED;
            log_fatal("Signaled!");
        }
        sleep(1);
        log_notice("Retry endpoint creation ...");
    }

    return endpoint;
}


int modelc_run(SimulationSpec* sim, bool run_async)
{
    assert(sim);
    errno = 0;

    /* Create Endpoint object. */
    log_notice("Create the Endpoint object ...");
    Endpoint* endpoint = _create_endpoint(sim);
    if (endpoint == NULL) {
        log_fatal("Could not create endpoint!");
    }

    /* Setup Sim UID. */
    if (sim->uid == 0) sim->uid = endpoint->uid;
    for (ModelInstanceSpec* _instptr = sim->instance_list;
        _instptr && _instptr->name; _instptr++) {
        if (_instptr->uid) {
            /* Set Sim UID to that of the first specified Model. */
            sim->uid = _instptr->uid;
            break;
        }
    }
    log_debug("sim->uid = %d", sim->uid);
    /* Setup Model UIDs. */
    int inst_counter = 0;
    for (ModelInstanceSpec* _instptr = sim->instance_list;
        _instptr && _instptr->name; _instptr++) {
        /* Generate a UID for this Model. */
        uint32_t _uid = (inst_counter * 10000) + sim->uid;
        if (_instptr->uid == 0) _instptr->uid = _uid;
        log_debug("mi[%d]->uid = %d", inst_counter, _instptr->uid);
        inst_counter++;
    }

    /* Create Controller object. */
    log_notice("Create the Controller object ...");
    controller_init(endpoint, sim);

    /* Load all Simulation Models. */
    log_notice("Load and configure the Simulation Models ...");
    int rc = controller_load_models(sim);
    if (rc) log_fatal("Error loading Simulation Models!");

    /* Run async? */
    if (run_async == true) {
        log_notice("Setup for async Simulation Model run ...");
        controller_bus_ready(sim);
        return 0;
    }

    /* Otherwise, handover to the controller and do synchronous run. */
    log_notice("Run the Simulation ...");
    errno = 0;
    controller_run(sim);

    if (errno == ECANCELED) return errno;
    return 0; /* Caller can inspect errno to determine any conditions. */
}


int modelc_sync(SimulationSpec* sim)
{
    assert(sim);

    /* Async operation:
     * Models simulation environemnt manually syncs.
     * do_step() callbacks for each model function which activates, indicates
     * to models simulation environemnt _which_ model functions should run as
     * well as the start and stop times from the next step. */
    errno = 0;
    if (sim->mode_loopback) {
        return controller_step_phased(sim);
    } else {
        return controller_step(sim);
    }
}


void modelc_shutdown(SimulationSpec* sim)
{
    /* Request and exit from the run loop.
       NOTICE: This is called from interrupt code, only set variables, then
       let controller_run() exit by itself.
    */
    __stop_request = 1;
    controller_stop(sim);
}


void modelc_exit(SimulationSpec* sim)
{
    controller_dump_debug(sim);
    controller_exit(sim);
    _destroy_model_instances(sim);
}
