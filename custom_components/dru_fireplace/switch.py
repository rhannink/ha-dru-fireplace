from dataclasses import dataclass
from datetime import timedelta
from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.core import callback
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util
from .const import *
from .entity import DruEntity

# The fireplace needs time to process a command over RF (and to ignite), so a
# refresh right after the command still reads the old state. Show the requested
# state immediately and confirm it with a delayed refresh instead.
CONFIRM_REFRESH_DELAY = 10  # seconds
PENDING_STATE_TIMEOUT = 90  # seconds


@dataclass(frozen=True, kw_only=True)
class Desc(SwitchEntityDescription):
    bit: int
    on_action: int
    off_action: int


SWITCHES = (
    Desc(key="main_burner", translation_key="main_burner", bit=STATUS_MAIN_BURNER, on_action=ACTION_MAIN_BURNER_ON, off_action=ACTION_MAIN_BURNER_OFF),
    Desc(key="second_burner", translation_key="second_burner", bit=STATUS_SECOND_BURNER, on_action=ACTION_SECOND_BURNER_ON, off_action=ACTION_SECOND_BURNER_OFF),
    Desc(key="wave", translation_key="wave", bit=STATUS_WAVE, on_action=ACTION_WAVE_ON, off_action=ACTION_WAVE_OFF),
)


class DruSwitch(DruEntity, SwitchEntity):
    def __init__(self, entry, description):
        super().__init__(entry)
        self.entity_description = description
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        self._pending_state = None
        self._pending_deadline = None
        self._cancel_confirm_refresh = None

    @property
    def is_on(self):
        if self._pending_state is not None:
            return self._pending_state
        return self.coordinator.data.status_bit(self.entity_description.bit)

    @callback
    def _handle_coordinator_update(self):
        if self._pending_state is not None:
            actual = self.coordinator.data.status_bit(self.entity_description.bit)
            if actual == self._pending_state or dt_util.utcnow() >= self._pending_deadline:
                self._pending_state = None
                self._pending_deadline = None
        super()._handle_coordinator_update()

    async def async_turn_on(self, **kwargs):
        await self._async_send(self.entity_description.on_action, True)

    async def async_turn_off(self, **kwargs):
        await self._async_send(self.entity_description.off_action, False)

    async def _async_send(self, action, target_state):
        await self.device.async_action(action)
        self._pending_state = target_state
        self._pending_deadline = dt_util.utcnow() + timedelta(seconds=PENDING_STATE_TIMEOUT)
        self.async_write_ha_state()

        if self._cancel_confirm_refresh is not None:
            self._cancel_confirm_refresh()
        self._cancel_confirm_refresh = async_call_later(
            self.hass, CONFIRM_REFRESH_DELAY, self._async_confirm_refresh
        )

    async def _async_confirm_refresh(self, _now):
        self._cancel_confirm_refresh = None
        await self.coordinator.async_request_refresh()

    async def async_will_remove_from_hass(self):
        if self._cancel_confirm_refresh is not None:
            self._cancel_confirm_refresh()
            self._cancel_confirm_refresh = None
        await super().async_will_remove_from_hass()


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(DruSwitch(entry, d) for d in SWITCHES)
