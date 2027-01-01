"""Embedded C runtime string for NC-0."""

C_RUNTIME_SOURCE = r"""
/* Zen NC-0 runtime */
#define _POSIX_C_SOURCE 200809L
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <stdint.h>
#include <setjmp.h>
static char *z_strdup(const char *s){size_t n=strlen(s?s:"")+1;char *p=(char*)malloc(n);if(!p)return NULL;memcpy(p,s?s:"",n);return p;}
typedef enum{ZV_NULL=0,ZV_BOOL,ZV_INT,ZV_FLOAT,ZV_STR,ZV_FN} ZType;
typedef struct ZValue{ZType type;union{int b;int64_t i;double f;char *s;int fn_id;}as;} ZValue;
#define Z_ENV_CAP 256
#define Z_MAX_DEPTH 64
#define Z_MAX_STEPS 50000000LL
typedef struct ZEnv{struct ZEnv *parent;char *names[Z_ENV_CAP];ZValue values[Z_ENV_CAP];int is_const[Z_ENV_CAP];int count;} ZEnv;
static ZEnv *z_env;static int64_t z_steps;static int z_call_depth;static jmp_buf z_err_jmp;static char z_err_msg[256];
static void z_panic(const char *msg){snprintf(z_err_msg,sizeof(z_err_msg),"%s",msg);longjmp(z_err_jmp,1);}
static void z_tick(void){z_steps++;if(z_steps>Z_MAX_STEPS)z_panic("Runtime step limit exceeded");}
static ZValue z_null(void){ZValue v;v.type=ZV_NULL;v.as.i=0;return v;}
static ZValue z_bool(int b){ZValue v;v.type=ZV_BOOL;v.as.b=b?1:0;return v;}
static ZValue z_int(int64_t i){ZValue v;v.type=ZV_INT;v.as.i=i;return v;}
static ZValue z_float(double f){ZValue v;v.type=ZV_FLOAT;v.as.f=f;return v;}
static ZValue z_str(const char *s){ZValue v;v.type=ZV_STR;v.as.s=z_strdup(s?s:"");if(!v.as.s)z_panic("out of memory");return v;}
static ZValue z_fn(int id){ZValue v;v.type=ZV_FN;v.as.fn_id=id;return v;}
static int z_is_number(ZValue v){return v.type==ZV_INT||v.type==ZV_FLOAT;}
static double z_as_number(ZValue v){if(v.type==ZV_INT)return (double)v.as.i;if(v.type==ZV_FLOAT)return v.as.f;z_panic("expected number");return 0.0;}
static void z_env_init(ZEnv *e,ZEnv *parent){e->parent=parent;e->count=0;}
static ZEnv *z_push_env(ZEnv *parent){ZEnv *e=(ZEnv*)malloc(sizeof(ZEnv));if(!e)z_panic("out of memory");z_env_init(e,parent);return e;}
static void z_define(ZEnv *e,const char *name,ZValue val,int is_const){if(e->count>=Z_ENV_CAP)z_panic("too many locals in environment");e->names[e->count]=z_strdup(name);if(!e->names[e->count])z_panic("out of memory");e->values[e->count]=val;e->is_const[e->count]=is_const;e->count++;}
static int z_find(ZEnv *e,const char *name,ZEnv **out_env,int *out_idx){for(ZEnv *cur=e;cur;cur=cur->parent){for(int i=0;i<cur->count;i++){if(strcmp(cur->names[i],name)==0){*out_env=cur;*out_idx=i;return 1;}}}return 0;}
static ZValue z_get(ZEnv *e,const char *name){ZEnv *found;int idx;if(!z_find(e,name,&found,&idx)){char buf[128];snprintf(buf,sizeof(buf),"Undefined variable '%s'",name);z_panic(buf);}return found->values[idx];}
static void z_assign(ZEnv *e,const char *name,ZValue val){ZEnv *found;int idx;if(!z_find(e,name,&found,&idx)){char buf[128];snprintf(buf,sizeof(buf),"Undefined variable '%s'",name);z_panic(buf);}if(found->is_const[idx]){char buf[128];snprintf(buf,sizeof(buf),"Cannot assign to constant '%s'",name);z_panic(buf);}found->values[idx]=val;}
static int z_primitive_equal(ZValue a,ZValue b){if(a.type!=b.type)return 0;switch(a.type){case ZV_NULL:return 1;case ZV_BOOL:return a.as.b==b.as.b;case ZV_INT:return a.as.i==b.as.i;case ZV_FLOAT:return a.as.f==b.as.f;case ZV_STR:return strcmp(a.as.s?a.as.s:"",b.as.s?b.as.s:"")==0;default:z_panic("Equality requires primitive values");return 0;}}
static ZValue z_binary(const char *op,ZValue left,ZValue right){
if(strcmp(op,"&&")==0){if(left.type!=ZV_BOOL||right.type!=ZV_BOOL)z_panic("Operands of '&&' must be Boolean");return z_bool(left.as.b&&right.as.b);}
if(strcmp(op,"||")==0){if(left.type!=ZV_BOOL||right.type!=ZV_BOOL)z_panic("Operands of '||' must be Boolean");return z_bool(left.as.b||right.as.b);}
if(strcmp(op,"==")==0)return z_bool(z_primitive_equal(left,right));
if(strcmp(op,"!=")==0)return z_bool(!z_primitive_equal(left,right));
if(strcmp(op,"+")==0||strcmp(op,"-")==0||strcmp(op,"*")==0||strcmp(op,"/")==0||strcmp(op,"%")==0||strcmp(op,"<")==0||strcmp(op,"<=")==0||strcmp(op,">")==0||strcmp(op,">=")==0){
if(!z_is_number(left)||!z_is_number(right)){char buf[64];snprintf(buf,sizeof(buf),"Operands of '%s' must be numbers",op);z_panic(buf);}
int both_int=(left.type==ZV_INT&&right.type==ZV_INT);
if(strcmp(op,"/")==0){if((right.type==ZV_INT&&right.as.i==0)||(right.type==ZV_FLOAT&&right.as.f==0.0))z_panic("Division by zero");double r=z_as_number(left)/z_as_number(right);if(!isfinite(r))z_panic("Float result must be finite");return z_float(r);}
if(strcmp(op,"%")==0){if(!both_int)z_panic("Operands of '%' must be numbers");if(right.as.i==0)z_panic("Modulo by zero");return z_int(left.as.i%right.as.i);}
if(strcmp(op,"+")==0){if(both_int)return z_int(left.as.i+right.as.i);double r=z_as_number(left)+z_as_number(right);if(!isfinite(r))z_panic("Float result must be finite");return z_float(r);}
if(strcmp(op,"-")==0){if(both_int)return z_int(left.as.i-right.as.i);double r=z_as_number(left)-z_as_number(right);if(!isfinite(r))z_panic("Float result must be finite");return z_float(r);}
if(strcmp(op,"*")==0){if(both_int)return z_int(left.as.i*right.as.i);double r=z_as_number(left)*z_as_number(right);if(!isfinite(r))z_panic("Float result must be finite");return z_float(r);}
{double a=z_as_number(left),b=z_as_number(right);if(strcmp(op,"<")==0)return z_bool(a<b);if(strcmp(op,"<=")==0)return z_bool(a<=b);if(strcmp(op,">")==0)return z_bool(a>b);return z_bool(a>=b);}}
{char buf[64];snprintf(buf,sizeof(buf),"Unknown binary operator '%s'",op);z_panic(buf);}return z_null();}
static ZValue z_unary(const char *op,ZValue operand){
if(strcmp(op,"!")==0){if(operand.type!=ZV_BOOL)z_panic("Operand of '!' must be a Boolean");return z_bool(!operand.as.b);}
if(strcmp(op,"-")==0){if(!z_is_number(operand))z_panic("Operand of unary '-' must be a number");if(operand.type==ZV_INT)return z_int(-operand.as.i);double r=-operand.as.f;if(!isfinite(r))z_panic("Float result must be finite");return z_float(r);}
{char buf[64];snprintf(buf,sizeof(buf),"Unknown unary operator '%s'",op);z_panic(buf);}return z_null();}
static void z_print_value(ZValue v){switch(v.type){case ZV_NULL:printf("None\n");break;case ZV_BOOL:printf("%s\n",v.as.b?"True":"False");break;case ZV_INT:printf("%lld\n",(long long)v.as.i);break;case ZV_FLOAT:{double f=v.as.f;if(f==(int64_t)f&&isfinite(f))printf("%.1f\n",f);else printf("%.17g\n",f);break;}case ZV_STR:printf("'%s'\n",v.as.s?v.as.s:"");break;case ZV_FN:printf("<fn>\n");break;default:printf("None\n");break;}}
"""
