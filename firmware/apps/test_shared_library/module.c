/* Loaded independently of the firmware; imports are resolved by the loader. */
extern int host_counter;
extern int host_callback(int);
int module_state = 7;
int *module_pointer = &module_state;
static int zero_initialized;

int module_entry(int increment)
{
    module_state += increment;
    ++zero_initialized;
    return host_callback(*module_pointer + host_counter + zero_initialized);
}
