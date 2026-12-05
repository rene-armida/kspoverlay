import { createApp, defineComponent } from 'vue';
import Chrono from '/static/chrono.js';

//'display' modes come from kspoverlay.py Display enum
const Display = Object.freeze({
    Standby: 'standby',
    Flight: 'flight',
    Prelaunch: 'prelaunch',
    Launch: 'launch',
    EDL: 'edl',
    BURN: 'burn',
})

// NOTE: other components aren't yet used
const PrelaunchDisplay = defineComponent({
    template: ``,
    data: {
        launchLocation: "KSC, Rhode"
    }
})

const LaunchDisplay = defineComponent({
    template: ``
})
// END disused components

const FlightSceneDisplay = defineComponent({
    data: {
        launchLocation: "KSC, Rhode"
    }
})

const _launchLocation = function (updateData) {
    if( updateData.soi_name == "Kerbin" ) {
        return "KSC // Kerbin";
    }
    if( updateData.soi_name == "Rhode" ) {
        return "KSC // Rhode";
    }
    if( updateData.soi_name == "Lua" ) {
        return "Reclaimed Spaceport // Lua";
    }
}

function mountApp() {
    const refreshIntervalMs = 1000;

    createApp({
        data() {
            return {
                updateData: {},
                computed: {},
            }
        },
        methods: {
            async update() {
                try {
                    const resp = await fetch("/update/_latest");
                    this.updateData = (await resp.json());
                    this.computed = {
                        launchLocation: _launchLocation(this.updateData),
                    }
                } catch (error) {
                    console.log('Error! Could not reach the backend');
                }

            }
        },
        mounted() {
            setInterval(this.update, refreshIntervalMs);
        }
    })
    .component("Chrono", Chrono)
    .component("FlightSceneDisplay", FlightSceneDisplay)
    .mount("#main");
}

export default {
    "mountApp": mountApp
}
