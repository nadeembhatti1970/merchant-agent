{{/*
Expand the name of the chart.
*/}}
{{- define "merchant-agent.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Create a default fully qualified app name.
*/}}
{{- define "merchant-agent.fullname" -}}
{{- if .Values.fullnameOverride }}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- $name := default .Chart.Name .Values.nameOverride }}
{{- if contains $name .Release.Name }}
{{- .Release.Name | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" }}
{{- end }}
{{- end }}
{{- end }}

{{- define "merchant-agent.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
{{- end }}

{{- define "merchant-agent.labels" -}}
helm.sh/chart: {{ include "merchant-agent.chart" . }}
{{ include "merchant-agent.selectorLabels" . }}
{{- if .Chart.AppVersion }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
{{- end }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end }}

{{- define "merchant-agent.selectorLabels" -}}
app.kubernetes.io/name: {{ include "merchant-agent.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{- define "merchant-agent.serviceAccountName" -}}
{{- if .Values.serviceAccount.create }}
{{- default (include "merchant-agent.fullname" .) .Values.serviceAccount.name }}
{{- else }}
{{- default "default" .Values.serviceAccount.name }}
{{- end }}
{{- end }}

{{- define "merchant-agent.claimName" -}}
{{- default (printf "%s-data" (include "merchant-agent.fullname" .)) .Values.persistence.existingClaim }}
{{- end }}

{{- define "merchant-agent.secretName" -}}
{{- default "" .Values.secrets.existingSecret }}
{{- end }}

{{- define "merchant-agent.openrouterSecretName" -}}
{{- default .Values.secrets.existingSecret .Values.openrouter.existingSecret }}
{{- end }}
