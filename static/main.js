import { createApp, defineComponent } from 'vue';
import Chrono from '/static/chrono.js';

//'display' modes come from kspoverlay.py Display enum
const Display = Object.freeze({
    Standby: 'standby',
    Flight: 'flight',
    Prelaunch: 'prelaunch',
    Launch: 'launch',
    EDL: 'edl',
    Burn: 'burn',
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
        return "Kerbal Space Center // Kerbin";
    }
    if( updateData.soi_name == "Rhode" ) {
        return "Kerbal Space Center // Rhode";
    }
    if( updateData.soi_name == "Lua" ) {
        return "Reclaimed Spaceport // Lua";
    }
}

const _relStep = function (updateData, relIdx) {
    if( ! updateData.steps ) {
        return '';
    }
    let idx = Math.max( 0, Math.min( updateData.cur_step + relIdx, updateData.steps.length - 1));
    return updateData.steps[idx];
}

function mountApp() {
    // setting under 1000ms requires a new implementation
    // rate is capped at 1/s for background tabs, not sure what applies in OBS
    const refreshIntervalMs = 350;
    const updateAgeThreshold = 2000;
    let params = new URLSearchParams(document.location.search);
    const allowStaleUpdates = parseInt(params.get("stale") || "0");

    createApp({
        data() {
            return {
                updateData: {},
                launchLocation: '',
                prevStep: '',
                curStep: '',
                nextStep: '',
                lastUpdateStep: NaN,
            }
        },
        methods: {
            async update() {
                try {
                    const resp = await fetch("/update/_latest");
                    this.updateData = (await resp.json());
                } catch (error) {
                    console.log('Error! Could not reach the backend');
                    return;
                }
                // annotations for 'display' - make sure we're seeing recent data
                // see https://stackoverflow.com/questions/9756120/how-do-i-get-a-utc-timestamp-in-javascript
                if( !allowStaleUpdates ) {
                    let now = Math.floor((new Date()).getTime() / 1000);
                    let updateAge = now - this.updateData.irl_time;
                    if (updateAge > updateAgeThreshold) {
                        console.log('WARNING: old data received, age: ' + updateAge);
                        this.updateData.display = 'standby';
                        return;
                    }
                }

                // annotations for engines and propellants
                let cumEngineLeft = 0;
                for (var engine of this.updateData.engines) {
                    engine.thrust_fill_left = cumEngineLeft;
                    cumEngineLeft += engine.thrust_fill;
                }
                for (var propellant of this.updateData.propellants) {
                    if(propellant.capacity) {
                        propellant.fill = Math.round((propellant.amount / propellant.capacity) * 100);
                    } else {
                        propellant.fill = 0;
                    }
                    if(propellant.density > 0) {
                        let amount_mass = propellant.amount * propellant.density;
                        let amount_mass_short = Math.round(amount_mass * 10) / 10;
                        propellant.display_amount = amount_mass_short + 't';
                        // propellant.capacity_mass = propellant.capacity * propellant.density;
                    } else {
                        propellant.display_amount = propellant.fill + '%';
                    }
                }
                this.launchLocation = _launchLocation(this.updateData);
                this.prevStep = _relStep(this.updateData, -1);
                this.curStep = _relStep(this.updateData, 0);
                this.nextStep = _relStep(this.updateData, 1);

                if( this.lastUpdateStep != NaN && this.lastUpdateStep != this.updateData.cur_step ){
                    this.setMissionStepBlink();
                }
                this.lastUpdateStep = this.updateData.cur_step;
            },
            setMissionStepBlink() {
                let curStepLI = document.getElementById("curStage");
                if(!curStepLI) {
                    return;
                }
                curStepLI.classList.add("blinking");
                setInterval(this.clearMissionStepBlink, 2000);
            },
            clearMissionStepBlink() {
                let curStepLI = document.getElementById("curStage");
                if(!curStepLI) {
                    return;
                }
                curStepLI.classList.remove("blinking");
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
