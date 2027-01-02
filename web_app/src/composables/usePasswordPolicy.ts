import { computed, ref } from 'vue';
import { createSettingLoader } from 'src/composables/createSettingLoader';
import AuthApiService from 'src/services/api/authApiService';

// The server's password-length rule, read from `/auth/capabilities` (FU-656)
// so a form can say "at least N characters" before the save without the
// number living on this side of the wire. `validate_password` stays the
// authority: it also refuses breach-list passwords, which no hint can show.
// Until the answer lands the hint is blank and nothing is refused here.

const minLength = ref<number | null>(null);
const setting = createSettingLoader({
    fetch: () => new AuthApiService().getCapabilitiesAsync(),
    apply: (caps) => { minLength.value = caps.minPasswordLength; },
});

export function usePasswordPolicy() {
    void setting.load();
    const hint = computed(() => (minLength.value === null ? '' : `At least ${minLength.value} characters`));
    function longEnough(value: string): boolean {
        return minLength.value === null || value.length >= minLength.value;
    }
    return { hint, longEnough };
}
