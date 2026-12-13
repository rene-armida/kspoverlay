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
    const refreshIntervalMs = 1000;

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
                let cumEngineLeft = 0;
                for (var engine of this.updateData.engines) {
                    engine.thrust_fill_left = cumEngineLeft;
                    cumEngineLeft += engine.thrust_fill;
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
