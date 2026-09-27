<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { $fetch } from 'ofetch'
import { useCsrf } from '../../composables/useCsrf'

const tab = ref<'users' | 'departments' | 'documents' | 'research'>('users')
const loading = ref(false)
const error = ref('')
const users = ref<any[]>([])
const departments = ref<any[]>([])
const user = ref({ user_id: '', name: '', department_id: '', active: true })
const department = ref({ department_id: '', name: '', parent_id: '' })
const acl = ref({ doc_id: '', title: '', tenant_id: 'default', visibility: 'all', subject_ids: '' })
const researchPolicy = ref({ tenant_id: 'default', allow_creator_plan: true, allow_creator_evidence: true, allow_creator_final: true, require_distinct_final_approver: false, timeout_seconds: 604800, timeout_action: 'wait' })
const researchApprovers = ref<any[]>([])
const researchApprover = ref({ tenant_id: 'default', department_id: '*', user_id: '', stage: 'final_report', enabled: true })
const { csrf, headerName } = useCsrf()

async function load() {
  loading.value = true; error.value = ''
  try {
    users.value = await $fetch('/api/agent-admin?resource=users')
    departments.value = await $fetch('/api/agent-admin?resource=departments')
    researchPolicy.value = await $fetch('/api/agent-admin?resource=research-approval-policy')
    researchApprovers.value = await $fetch('/api/agent-admin?resource=research-approvers')
  } catch (e: any) { error.value = e?.data?.detail || e?.message || '加载失败' } finally { loading.value = false }
}
async function saveUser() { await $fetch('/api/agent-admin', { method: 'POST', headers: { [headerName]: csrf() }, body: { action: 'user', ...user.value } }); await load() }
async function saveDepartment() { await $fetch('/api/agent-admin', { method: 'POST', headers: { [headerName]: csrf() }, body: { action: 'department', ...department.value } }); await load() }
async function saveAcl() { await $fetch('/api/agent-admin', { method: 'POST', headers: { [headerName]: csrf() }, body: { action: 'acl', ...acl.value, subject_ids: acl.value.subject_ids.split(',').map(x => x.trim()).filter(Boolean) } }); acl.value = { ...acl.value, doc_id: '', title: '', subject_ids: '' } }
async function saveResearchPolicy() { await $fetch('/api/agent-admin', { method: 'POST', headers: { [headerName]: csrf() }, body: { action: 'research_policy', ...researchPolicy.value } }); await load() }
async function saveResearchApprover() { await $fetch('/api/agent-admin', { method: 'POST', headers: { [headerName]: csrf() }, body: { action: 'research_approver', ...researchApprover.value } }); researchApprover.value.user_id = ''; await load() }
onMounted(load)
</script>

<template>
  <main class="admin-page">
    <header>
      <div>
        <h1>权限管理</h1><p class="muted">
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
      </button><button
        :class="{active: tab === 'research'}"
        @click="tab = 'research'"
      >
        研究审批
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
    <section v-else-if="tab === 'documents'">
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
    <section v-else>
      <h2>审批策略</h2>
      <div class="approval-grid">
        <label><input v-model="researchPolicy.allow_creator_plan" type="checkbox">允许创建人审批研究计划</label>
        <label><input v-model="researchPolicy.allow_creator_evidence" type="checkbox">允许创建人审批证据</label>
        <label><input v-model="researchPolicy.allow_creator_final" type="checkbox">允许创建人审批最终报告</label>
        <label><input v-model="researchPolicy.require_distinct_final_approver" type="checkbox">最终报告必须由另一人复核</label>
      </div>
      <div class="form">
        <input v-model.number="researchPolicy.timeout_seconds" type="number" min="60" max="2592000" placeholder="审批超时秒数">
        <select v-model="researchPolicy.timeout_action"><option value="wait">超时后继续等待</option><option value="cancel">超时后自动取消</option></select>
        <button @click="saveResearchPolicy">保存审批策略</button>
      </div>
      <p class="muted">系统绝不会超时自动批准。启用“双人复核”后，报告创建人即使拥有普通审批权也不能发布自己的最终报告。</p>
      <h2>委派审批人</h2>
      <div class="form">
        <input v-model="researchApprover.user_id" placeholder="审批人用户 ID">
        <input v-model="researchApprover.department_id" placeholder="适用部门 ID，* 表示全部">
        <select v-model="researchApprover.stage"><option value="plan">研究计划</option><option value="scope_change">范围/预算</option><option value="evidence_review">证据审查</option><option value="final_report">最终报告</option><option value="*">全部阶段</option></select>
        <select v-model="researchApprover.enabled"><option :value="true">授予</option><option :value="false">撤销</option></select>
        <button @click="saveResearchApprover">保存审批人</button>
      </div>
      <table><tr><th>用户</th><th>适用部门</th><th>审批阶段</th></tr><tr v-for="item in researchApprovers" :key="`${item.user_id}-${item.department_id}-${item.stage}`"><td>{{ item.user_id }}</td><td>{{ item.department_id }}</td><td>{{ item.stage }}</td></tr></table>
    </section>
  </main>
</template>

<style scoped>
.admin-page{width:100%;max-width:1120px;height:100%;margin:0 auto;padding:32px 28px;overflow-y:auto;color:var(--ui-text)}
.admin-page header{display:flex;justify-content:space-between;align-items:flex-end;gap:16px;padding-bottom:20px;border-bottom:1px solid var(--ui-border)}
h1{font-size:1.5rem;font-weight:600;letter-spacing:-.025em;color:var(--ui-text-highlighted)}
h2{margin:28px 0 12px;font-size:1rem;font-weight:600;color:var(--ui-text-highlighted)}
.muted{margin-top:5px;color:var(--ui-text-muted);font-size:.875rem}
.error{margin:16px 0;border:1px solid color-mix(in srgb,var(--color-red-500) 28%,transparent);background:color-mix(in srgb,var(--color-red-500) 8%,transparent);color:var(--color-red-600);padding:12px 14px;border-radius:10px;font-size:.875rem}
nav{display:flex;gap:2px;margin:20px 0 24px;border-bottom:1px solid var(--ui-border);overflow-x:auto}
button{min-height:36px;border:1px solid var(--ui-border);background:var(--ui-bg);border-radius:8px;padding:8px 12px;color:var(--ui-text);font-size:.875rem;font-weight:500;cursor:pointer;transition:background-color .14s ease,color .14s ease,border-color .14s ease}
button:hover{background:var(--ui-bg-elevated);color:var(--ui-text-highlighted)}
nav button{margin-bottom:-1px;border-color:transparent;border-radius:7px 7px 0 0;background:transparent;color:var(--ui-text-muted)}
nav button.active{border-color:var(--ui-border);border-bottom-color:var(--ui-bg);color:var(--workspace-accent)}
.form{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:20px;padding:16px 0}
.form button{background:var(--workspace-accent-strong);border-color:var(--workspace-accent-strong);color:#fffaf0}
input,select{min-width:170px;min-height:38px;border:1px solid var(--ui-border);border-radius:8px;background:var(--ui-bg);padding:8px 10px;color:var(--ui-text-highlighted);font-size:.875rem}
input:focus,select:focus{border-color:var(--workspace-accent);outline:2px solid color-mix(in srgb,var(--workspace-accent) 15%,transparent);outline-offset:1px}
table{width:100%;border-collapse:collapse;font-size:.875rem}
th,td{text-align:left;border-bottom:1px solid var(--ui-border);padding:12px 10px}
th{color:var(--ui-text-muted);font-size:.75rem;font-weight:500}
.approval-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin:12px 0 8px}
.approval-grid label{display:flex;align-items:center;gap:9px;border:1px solid var(--ui-border);border-radius:8px;padding:11px;font-size:.875rem}
.approval-grid input{min-width:auto;min-height:auto}
@media(max-width:700px){.admin-page{padding:24px 16px}.admin-page header{align-items:flex-start}.form{display:grid}.form input,.form select,.form button{width:100%}.approval-grid{grid-template-columns:1fr}table{display:block;overflow-x:auto;white-space:nowrap}}
</style>
