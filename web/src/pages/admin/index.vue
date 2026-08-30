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
.admin-page{max-width:1100px;margin:0 auto;padding:40px 28px;color:#242424}.admin-page header{display:flex;justify-content:space-between;align-items:flex-start}.eyebrow{font-size:12px;letter-spacing:.12em;color:#777}.muted{color:#777}.error{background:#fff1f0;color:#b42318;padding:12px;border-radius:8px}nav{display:flex;gap:8px;margin:28px 0 18px;border-bottom:1px solid #e5e5e5}button{border:1px solid #ddd;background:#fff;border-radius:8px;padding:9px 14px;cursor:pointer}button.active{background:#222;color:white}.form{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:20px}input,select{border:1px solid #ddd;border-radius:8px;padding:10px;min-width:160px}table{width:100%;border-collapse:collapse}th,td{text-align:left;border-bottom:1px solid #eee;padding:12px}.approval-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;margin:16px 0}.approval-grid label{display:flex;align-items:center;gap:8px}.approval-grid input{min-width:auto}
</style>
