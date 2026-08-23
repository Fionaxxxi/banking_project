<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { $fetch } from 'ofetch'
import { useCsrf } from '../../composables/useCsrf'

const tab = ref<'users' | 'departments' | 'documents'>('users')
const loading = ref(false)
const error = ref('')
const users = ref<any[]>([])
const departments = ref<any[]>([])
const user = ref({ user_id: '', name: '', department_id: '', active: true })
const department = ref({ department_id: '', name: '', parent_id: '' })
const acl = ref({ doc_id: '', title: '', tenant_id: 'default', visibility: 'all', subject_ids: '' })
const { csrf, headerName } = useCsrf()

async function load() {
  loading.value = true; error.value = ''
  try {
    users.value = await $fetch('/api/agent-admin?resource=users')
    departments.value = await $fetch('/api/agent-admin?resource=departments')
  } catch (e: any) { error.value = e?.data?.detail || e?.message || '加载失败' } finally { loading.value = false }
}
async function saveUser() { await $fetch('/api/agent-admin', { method: 'POST', headers: { [headerName]: csrf() }, body: { action: 'user', ...user.value } }); await load() }
async function saveDepartment() { await $fetch('/api/agent-admin', { method: 'POST', headers: { [headerName]: csrf() }, body: { action: 'department', ...department.value } }); await load() }
async function saveAcl() { await $fetch('/api/agent-admin', { method: 'POST', headers: { [headerName]: csrf() }, body: { action: 'acl', ...acl.value, subject_ids: acl.value.subject_ids.split(',').map(x => x.trim()).filter(Boolean) } }); acl.value = { ...acl.value, doc_id: '', title: '', subject_ids: '' } }
onMounted(load)
</script>

<template>
  <main class="admin-page">
    <header>
      <div>
        <p class="eyebrow">
          ACCESS CONTROL
        </p><h1>权限管理后台</h1><p class="muted">
          管理用户、部门和知识库文件可见范围。
        </p>
      </div><button @click="load">
        刷新
      </button>
    </header>
    <p
      v-if="error"
      class="error"
    >
      {{ error }}
    </p>
    <nav>
      <button
        :class="{active: tab === 'users'}"
        @click="tab = 'users'"
      >
        用户
      </button><button
        :class="{active: tab === 'departments'}"
        @click="tab = 'departments'"
      >
        部门
      </button><button
        :class="{active: tab === 'documents'}"
        @click="tab = 'documents'"
      >
        文件权限
      </button>
    </nav>
    <section v-if="tab === 'users'">
      <div class="form">
        <input
          v-model="user.user_id"
          placeholder="用户 ID"
        ><input
          v-model="user.name"
          placeholder="姓名"
        ><input
          v-model="user.department_id"
          placeholder="部门 ID"
        ><button @click="saveUser">
          保存用户
        </button>
      </div><table>
        <tr><th>ID</th><th>姓名</th><th>部门</th><th>状态</th></tr><tr
          v-for="item in users"
          :key="item.user_id"
        >
          <td>{{ item.user_id }}</td><td>{{ item.name }}</td><td>{{ item.department_id || '-' }}</td><td>{{ item.active ? '启用' : '停用' }}</td>
        </tr>
      </table>
    </section>
    <section v-else-if="tab === 'departments'">
      <div class="form">
        <input
          v-model="department.department_id"
          placeholder="部门 ID"
        ><input
          v-model="department.name"
          placeholder="部门名称"
        ><input
          v-model="department.parent_id"
          placeholder="上级部门 ID"
        ><button @click="saveDepartment">
          保存部门
        </button>
      </div><table>
        <tr><th>ID</th><th>名称</th><th>上级</th></tr><tr
          v-for="item in departments"
          :key="item.department_id"
        >
          <td>{{ item.department_id }}</td><td>{{ item.name }}</td><td>{{ item.parent_id || '-' }}</td>
        </tr>
      </table>
    </section>
    <section v-else>
      <div class="form">
        <input
          v-model="acl.doc_id"
          placeholder="文档 ID"
        ><input
          v-model="acl.title"
          placeholder="文档标题"
        ><select v-model="acl.visibility">
          <option value="all">
            全员
          </option><option value="users">
            指定用户
          </option><option value="departments">
            指定部门
          </option>
        </select><input
          v-model="acl.subject_ids"
          placeholder="用户/部门 ID，逗号分隔"
        ><button @click="saveAcl">
          保存权限
        </button>
      </div><p class="muted">
        保存后，检索会按当前用户身份自动生成 doc_ids 白名单。
      </p>
    </section>
  </main>
</template>

<style scoped>
.admin-page{max-width:1100px;margin:0 auto;padding:40px 28px;color:#242424}.admin-page header{display:flex;justify-content:space-between;align-items:flex-start}.eyebrow{font-size:12px;letter-spacing:.12em;color:#777}.muted{color:#777}.error{background:#fff1f0;color:#b42318;padding:12px;border-radius:8px}nav{display:flex;gap:8px;margin:28px 0 18px;border-bottom:1px solid #e5e5e5}button{border:1px solid #ddd;background:#fff;border-radius:8px;padding:9px 14px;cursor:pointer}button.active{background:#222;color:white}.form{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:20px}input,select{border:1px solid #ddd;border-radius:8px;padding:10px;min-width:160px}table{width:100%;border-collapse:collapse}th,td{text-align:left;border-bottom:1px solid #eee;padding:12px}
</style>
