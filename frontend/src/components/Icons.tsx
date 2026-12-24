import type { LucideIcon, LucideProps } from 'lucide-react'
import {
  Activity,
  Archive,
  ArrowRight,
  ArrowUp,
  Bell,
  Bot,
  Brain,
  Building2,
  Check,
  ChevronDown,
  ChevronRight,
  CircleCheck,
  CircleX,
  Clock,
  Copy,
  Database,
  Download,
  FileText,
  Folder,
  Globe,
  ImagePlus,
  LayoutDashboard,
  LayoutGrid,
  List,
  ListChecks,
  Lock,
  LogOut,
  Mail,
  Menu,
  MessageSquare,
  Monitor,
  Moon,
  PanelLeft,
  Pencil,
  Play,
  Plug,
  RotateCcw,
  ScrollText,
  Search,
  Send,
  Settings,
  ShieldCheck,
  Sparkles,
  SquarePen,
  Sun,
  Trash2,
  User,
  Users,
  Workflow,
  X,
} from 'lucide-react'

// One icon set for the whole app (Lucide), one stroke weight. Pages keep
// importing these names; the drawing comes from lucide-react.
// Every export is a component made by icon(); the fast-refresh rule cannot see it.
/* oxlint-disable react/only-export-components */
type IconProps = LucideProps & { size?: number }

function icon(Glyph: LucideIcon) {
  return function Icon({ size = 18, strokeWidth = 1.75, ...rest }: IconProps) {
    return <Glyph size={size} strokeWidth={strokeWidth} aria-hidden="true" {...rest} />
  }
}

export const IconDashboard = icon(LayoutDashboard)
export const IconChat = icon(MessageSquare)
export const IconDocument = icon(FileText)
export const IconUsers = icon(Users)
export const IconShield = icon(ShieldCheck)
export const IconAudit = icon(ScrollText)
export const IconSettings = icon(Settings)
export const IconLogout = icon(LogOut)
export const IconSearch = icon(Search)
export const IconBell = icon(Bell)
export const IconSend = icon(Send)
export const IconClock = icon(Clock)
export const IconDatabase = icon(Database)
export const IconArrowRight = icon(ArrowRight)
export const IconLock = icon(Lock)
export const IconPlug = icon(Plug)
export const IconMail = icon(Mail)
export const IconSparkle = icon(Sparkles)
export const IconCheck = icon(Check)
export const IconMenu = icon(Menu)
export const IconTrash = icon(Trash2)
export const IconBuilding = icon(Building2)
export const IconCopy = icon(Copy)
export const IconRegenerate = icon(RotateCcw)
export const IconChevronDown = icon(ChevronDown)
export const IconDownload = icon(Download)
export const IconGrid = icon(LayoutGrid)
export const IconList = icon(List)
export const IconUser = icon(User)
export const IconClose = icon(X)
export const IconSidebar = icon(PanelLeft)
export const IconNewChat = icon(SquarePen)
export const IconArrowUp = icon(ArrowUp)
export const IconFolder = icon(Folder)
export const IconGlobe = icon(Globe)
export const IconImage = icon(ImagePlus)
export const IconAgent = icon(Bot)
export const IconMemory = icon(Brain)
export const IconMissions = icon(ListChecks)
export const IconProcess = icon(Workflow)
export const IconActivity = icon(Activity)
export const IconArchive = icon(Archive)
export const IconChevronRight = icon(ChevronRight)
export const IconSuccess = icon(CircleCheck)
export const IconFailure = icon(CircleX)
export const IconPlay = icon(Play)
export const IconEdit = icon(Pencil)
export const IconSun = icon(Sun)
export const IconMoon = icon(Moon)
export const IconSystem = icon(Monitor)
