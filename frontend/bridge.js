import {defineComponent,h,ref,onMounted,onUnmounted} from 'vue'
import {mount} from './Desk.jsx'
export default defineComponent({
 props:{api:Function,replay:Boolean},
 setup(props){const el=ref();let dispose
 onMounted(()=>dispose=mount(el.value,props.api,props.replay))
 onUnmounted(()=>dispose?.())
 return ()=>h('div',{ref:el})
 }
})
