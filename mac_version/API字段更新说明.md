# 字段更新：改成走 ASI 接口

「自动更新选填字段」原来是这样拿字段的：登录后打开一个现有产品，逐个点开 7 个 Tab，用 JS 扫 DOM，靠 `id` / `name` / `data-bind` / 旁边的 label 拼出字段名，靠 `required` 猜必填，某个 Tab 扫不到字段就整次失败。

现在改成读 ASI 自己的接口定义：`GET /api/api/lookup/criteria_list`（51 条 criteria 定义）+ 各 `lookup/*` 候选值。**上传产品的流程完全没有改动**，仍然按原来的页面填写走。

---

## 一、字段定义从哪来

| 项目 | 原来（DOM） | 现在（接口） |
| --- | --- | --- |
| 字段身份 | 猜出来的 `module:id/name/binding/label` | ASI 自己的 `CriteriaCode`（MTRL、PRCL、IMLO……） |
| 字段名 | 页面上的 label 文本，随界面改版漂移 | `criteria_list` 的 `DisplayName` / `Description` |
| 必填 | `element.required` / `aria-required` | criteria 定义的 `IsRequiredForOrder` 等标志位 |
| 顺序 | DOM 出现顺序 | `DisplaySequence` |
| 是否多选 | 看是不是 `multiple` | `IsMultipleChoiceAllowed` |
| 价格网格类型 | 无 | `DefaultPriceGridSubTypeCode`（REGL / STCH） |
| 某一个 Tab 扫不到 | 整次更新失败 | 只有那个 lookup 进 `api_failures`，其它照常 |

字段的 `api_path` 直接就是 Product DTO 坐标（`ProductConfigurations[0].ProductCriteriaSets[CriteriaCode=MTRL]`），不再是「页面第几个输入框」。

### 候选值（下拉选项）

`asi_options.json` 里各组选项现在也从接口取，并且**字典优先、criteria 兜底**：

| 选项组 | 接口 |
| --- | --- |
| product_color | `lookup/colors`（按色系分组，标签是操作员看到的名字） |
| material | `lookup/materials` |
| shape | `lookup/shapes` |
| product_theme | `lookup/themes` |
| imprint_method | `lookup/imprint_methods` |
| personalization_methods | `lookup/personalization_methods` |
| item_packaging | `lookup/packaging` |
| country | `lookup/countries` |
| select_size | `lookup/sizes` |
| imprint_location / artwork_information | `lookup/criteria?code=IMLO` / `?code=ARTW` |
| category | `lookup/product_categories` |
| price_code | `lookup/discount_rates?q=s`（拼成 `A/P 70%` 这种形式） |

为什么字典优先：`lookup/criteria?code=PRCL` 返回的是内部 `SetCodeValue` id，标签形如 `Medium Blue`；而操作员在页面上看到、Excel 里填的是 `Blue`。字典（`lookup/colors`）给的才是页面上那一套名字。

### 每个 lookup 的取值形态不一样，必须逐一对上

这是「字段更新之后候选值反而变少、填进去就报错」的直接原因。同一个 `lookup/*` 接口，返回结构分四种，早先只取顶层 `DisplayName`，于是一大批值被丢掉：

| 形态 | 接口 | 值在哪 | 只取顶层会得到 | 实际 |
| --- | --- | --- | --- | --- |
| 扁平列表 | `themes` | 定义顶层的 `SetCodeValues[].CodeValue` | 1 条（`General`） | **133** 个主题 |
| 分组 | `colors` | `CodeValueGroups[].SetCodeValues[].CodeValue` | 16 条（只有色系名） | 16 色系 + **103 个具体色名** |
| 分组 | `materials` / `sizes` | 同上（`materials` 另有顶层 `DisplayName`） | — | 71 种材料 / 275 个尺码 |
| 键值对 | `shapes` / `packaging` | `Value` | 0 条（没有 `DisplayName`） | 1272 个形状 / 18 种包装 |
| 扁平 | `imprint_methods` / `personalization_methods` | `CodeValue` | — | 18 / 17 |

颜色把色系名和具体色名**都给**：页面和 Excel 两种写法都接受，`BLUE` 与 `Medium Blue` 都在候选里。

实测合并进 `asi_options.json` 的效果（离线夹具）：

```
product_theme   133 -> 133
product_color    37 -> 135   （补回色系下的具体色名）
select_size      16 -> 291   （尺码组里所有具体尺码）
material         83 ->  75   （83 里原有 8 组重复项被去重，一条没丢）
imprint_method   17 ->  18
item_packaging   16 ->  18
price_code       15 ->  26
setup_charge_code 15 ->  26
category          0 -> 1169
```

## 二、字段增删能看见了

原来更新完只报「已读取 N 个字段」。现在完成提示里会分项报：

- **字段来源**：`ASI 接口`（或接口不可用时明确写「页面抓取（接口不可用）」）；
- **新增字段**：接口里有、字段目录里没有的 criteria（`status="new"`）；
- **已下线字段**：字段目录里有、接口已经没了的 criteria（自动标 `retired` 并从注册表剔除）；
- **目录补全字段**：接口有定义但目录里没有独立行的（LMIN / EVEN / SIND 这类）；
- **变化明细**：`key（label、必填、候选值数量等哪几项变了）`。

差异计算在 `asi_field_sync.field_registry_changes()`，注册表 schema 升到 `2`，字段里保存 `code` / `criteria_type` / `api_path` / `kind` / `integration` / `options_source` / `present_in_product` 等接口元数据。

## 三、改动的文件

| 文件 | 作用 |
| --- | --- |
| `asi_api_fields.py`（新增） | 从接口取字段定义与候选值，产出与原来同构的注册表；接口不可用时可回退页面抓取 |
| `asi_field_catalog.json`（新增） | 字段目录静态基线：170 个字段身份 + 51 条 criteria 元数据 |
| `build_field_catalog.py`（新增） | 由参考项目的能力对照表重建上面这份目录 |
| `asi_field_sync.py` | schema v2；新增 `field_registry_changes()`；写入结果带 `scan_mode` / 新增 / 下线 / 变化明细 |
| `asi_ui.py` | 「自动更新选填字段」改走接口；完成提示按上面的分项输出，状态栏只留首行，明细进日志 |
| `tests/test_api_field_registry.py`（新增） | 11 个离线用例 |

**`asi_bot.py`、`upload_controls.py`、`tools.py` 一行未改** —— 上传产品的流程、页面填写、校验全部保持原样。

## 四、离线验证（不需要账号）

```powershell
cd D:\pyscripts_ys\asi_upload-main\asi_upload-main
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

用例覆盖：注册表结构与来源（`criteria_list` 只请求一次）、每个字段的 `api_path` 与 `CriteriaCode` 对得上、字典候选值优先（PRCL 的选项数与 `lookup/colors` 一致、`options_source="asi-api:product_color"`）、四种 lookup 形态都抽全（主题 ≥100 且含 `Racquetball`、颜色同时含 `BLUE` 与 `Medium Blue`、形状 ≥1000、包装含 `Banding`、尺码含 `OSFA`）、单个 lookup 失败不中断（缺 `countries` 仍进 `api_failures`）、产品 DTO 的 `present_in_product` 标记、新增／下线识别、落盘差异（改 label 后 `change_details` 报出来）、`normalize` 保留接口元数据。

夹具来自参考项目的实测抓包：`D:\pyscripts_ys\asi_api_version\runs\lookup\*.json`，可用环境变量 `ASI_LOOKUP_FIXTURES` 指向别处。

## 五、真机验证

打开软件点「自动更新选填字段」，登录 ASI 后看日志：

- `字段更新：ASI 接口读取成功，51 条 criteria` 这类来源行；
- `已读取 173 个动态字段：新增 0，目录补全 3，ASI 已下线 0`；
- 候选值：`product_color 由接口 lookup/colors 返回 115 个候选值` 这类每组的条数（颜色若只有十几个、形状为 0，说明取错了形态）；
- `已合并 N 组候选值`；
- 若有 `api_failures`，会逐条打印是哪个 lookup 失败（例如账号没有某个字典的权限）。

接口整体不可用时会自动回退原来的页面抓取，并在提示里写明「页面抓取（接口不可用）」，不会因为接口挂了就什么都更新不了。

## 六、当前边界

- 字段的**定义与候选值**走接口；页面上「某个控件此刻长什么样」不再关心，这也是原来出错的原因。
- 产品的**写入**（上传流程）没有改成接口，仍走原来的页面填写 —— 需要的话可以后续单独做。
- 属性组是否在产品上启用（例如这个产品有没有 THEM 组）只有读 Product DTO 才知道；字段更新只读 `criteria_list` 与字典，不打开任何产品。

## 七、ASI 改文案时的处理（2026-12 修复）

ASI 给一批产品类型改了名字（同一套 Code、两套文案），最早那版合并逻辑把新值「并集」进缓存、**从不删旧值**，于是出现两条连锁故障：

- 旧名留在 `asi_options.json` 里能过 Excel 预检，但页面下拉已经没有这个 option，`create_product` 匹配失败 → `产品创建失败`，一个都建不出来；
- 「自动更新选填字段」看起来更新成功了，实际缓存里新旧混着，越更新越乱。

现在三处一起改：

1. **候选值以接口为准替换**（`asi_field_sync.install_live_options`）
   接口返回非空的组，直接把 `options` 换成接口这一份（去重保序）；被换掉的旧值不再参与校验，但仍记进 `retired_options[组名]`（跨轮累积），只用于提示。
   接口为空的组保持原样，`validation_rules` 不动。
2. **老 Excel 里的旧名照样能上传**（`asi_value_aliases.py` + `asi_bot._match_product_type`）
   `asi_value_aliases.py` 存了 13 条「同一 Code 的旧文案 → 新文案」对照（`&`、逗号、大小写都会归一）。
   选择产品类型的顺序是：原文精确 → 别名换算后精确 → 互相包含 → 直接给 Code；占位项 `Select a product type`（value 为空）永远不会被选中。命中别名会在日志里写明 `产品类型已选择: Sports & Fitness（alias(Sports, Fitness, & Outdoors->Sports & Fitness)）`。
   匹配不到时日志会打印页面当前前 8 个可选项，方便对着 Excel 改。
3. **预检给出可读的原因**（`tools._eval_in_options_rule`）
   命中别名的旧名直接放行（不影响老表格上传）；确实已下线又没对应新名的值，报 `Product_Color: 'Navy Blue' 该项已从 ASI 下线`，不再是一句看不懂的「不在可选项中」。

`verify_field_update.py` 也同步加了输出：会列出 `retired_options` 汇总，以及 `product_type` 里有几项是 ASI 已改名的旧文案。

对应测试：`tests/test_value_aliases.py`、`tests/test_install_live_options.py`、`tests/test_product_type_match.py`、`tests/test_validation_alias.py`；全量 `python -m unittest discover -s tests` 为 46 个用例全绿。

客户机器上第一次点「自动更新选填字段」之后，`product_type` 会从 62 项收敛到接口的 47 项，旧的 15 项进 `retired_options`；之后老 Excel 里的 `Sports, Fitness, & Outdoors` 会走别名自动落到 `Sports & Fitness`（`$048`）。

### 已被彻底删掉的旧值也会当场报出来

产品类型里 `Holiday & Religious Items`（原 `$03Z`）和 `Other`（原 `$01S`）是被 ASI 直接删掉的，Code 都没了，没有新名可回落，只能换类型。这类值写死在 `asi_value_aliases.REMOVED_VALUES` 里，所以**不用等字段更新跑过**，预检当场就会拦：

```
Product_Type: 'Holiday & Religious Items' 该项已从 ASI 下线，页面上已经选不到，请改用现有的产品类型
Product_Type: 'Other' 该项已从 ASI 下线，页面上已经选不到，请改用现有的产品类型
```

跑过一次字段更新之后，它们也会同时进 `retired_options`，报错文案同样成立。

另外，如果候选值里还留着「已改名的旧文案」（字段更新没跑），预检不拦、但会在日志里提示一次：

```
候选值提示：product_type 里还有 ASI 已改名的旧文案 'Sports, Fitness, & Outdoors'（现行名称 'Sports & Fitness'）；
本次上传会自动映射，建议点一次「自动更新选填字段」把旧值清掉。
```

判定的优先级：**已删值（报错）→ 已改名（放行并提示）→ 现行值（放行）→ 不在候选（报错）**。有接近项时才附带 `（接近的可选项: …）`，没有就不显示。

### 别名从哪来（写死的 + 自动学的）

`asi_value_aliases.PRODUCT_TYPE_ALIASES` 里那 13 条是**写死的历史改名**：ASI 改名的那一刻我们并不知道，
客户手里的 Excel 又只有旧文案、`asi_options.json` 里也没存 Code，所以只能人工补一次。

从这次起它能自己学：字段更新时接口会返回 `lookup/product_types` 的「文案 → Code」对照（47 条），

- 每次更新把对照表落到 `asi_code_map.json`；
- 下一次更新时和上一次比，**Code 相同、文案变了**的就是改名，自动写进 `asi_value_aliases.json`（`{组: {旧文案: 新文案}}`）；
- 运行时的 `resolve()` 会读这个文件（按 mtime 缓存），硬编码表与它合并，改名链最多跟 5 跳；
- 完成提示里会多一行 `已自动记住 N 条改名对照：product_type（1）`。

所以以后再改名，不用改代码：点一次「自动更新选填字段」就记住了。写死那 13 条只作为「历史遗留」永远保留。
真正被删掉、没有 Code 可回落的（`Holiday & Religious Items` / `Other`）走 `REMOVED_VALUES`，
这些是删值不是改名，只能报错让操作员换类型。

实测（真实接口快照）：`product_type` 对照表 47 条；把 `Sports & Fitness` 改成 `Athletic & Fitness` 再跑一次，
自动学到 1 条：`{'product_type': {'Sports & Fitness': 'Athletic & Fitness'}}`。

## 八、登录凭证（2026-12-03 起不再内置任何默认账号密码）

以前 `main.py` 里写着 `DEFAULT_ASI_ID / DEFAULT_USERNAME / DEFAULT_PASSWORD`，打包出去等于把客户账号发出去。现已全部删除：

- `main.py` 的 `--asi-id / --username / --password` 默认值只来自环境变量 `ASI_ID / ASI_USERNAME / ASI_PASSWORD`，没有环境变量就是空；
- 三者任一为空时 `validate_config()` 直接报配置错误并以退出码 2 结束，不会带着空密码去登录；
- 界面（`asi_ui.py`）本来就只从 `settings.json` 读，空就空着，没有硬编码；
- 开发用的 `rea_open_site.py`、`probe_add_product_form.py` 也不再 `from main import DEFAULT_PASSWORD` 兜底，
  只认 `settings.json`（含 DPAPI 解密的 `password_protected`）或同名环境变量，缺了就明确报错退出；
- `tests/test_product_type_match.py` 里的假 ASI 号从真实号码改成了 `00000`。

验证方式：打包后对 `dist\ASI产品上传助手\` 全目录 `findstr /S /M /C:"Lln147258369" *`、`/C:"info@llncustom"` 均无命中。
