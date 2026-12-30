import {createApp} from 'vue'
import {createPinia} from 'pinia'
import {createRouter,createWebHashHistory,RouterView} from 'vue-router'
import App from './App.vue'
import './theme.css'
import 'element-plus/theme-chalk/el-message.css'
createApp(RouterView).use(createPinia()).use(createRouter({history:createWebHashHistory(),routes:[{path:'/:page?',component:App}]})).mount('#app')
